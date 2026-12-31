// gnome and kde do not let programs read the screen directly. their way is the portal:
//   org.freedesktop.portal.RemoteDesktop + ScreenCast on the session bus ask the student and
//   hand out a pipewire connection, on which the pictures arrive in shared memory
// where the desktop has no RemoteDesktop, or with --no-control, ScreenCast alone is used
#include "share_portal.hpp"
#include "screens.hpp"
#include "turn.hpp"
#include "wayland_link.hpp"
#include <algorithm>
#include <atomic>
#include <cctype>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <fcntl.h>
#include <fstream>
#include <functional>
#include <gio/gio.h>
#include <gio/gunixfdlist.h>
#include <pipewire/pipewire.h>
#include <spa/param/buffers.h>
#include <spa/param/video/format-utils.h>
#include <spa/param/video/type-info.h>
#include <spa/pod/builder.h>
#include <sys/stat.h>
#include <thread>
#include <unistd.h>

namespace {
constexpr const char* BUS="org.freedesktop.portal.Desktop";
constexpr const char* OBJ="/org/freedesktop/portal/desktop";
constexpr const char* CAST="org.freedesktop.portal.ScreenCast";
constexpr const char* DESK="org.freedesktop.portal.RemoteDesktop";
constexpr int64_t IDLE_MS=60000,ASK_MS=120000,REFUSED_MS=600000;

int64_t now_ms() {
  using namespace std::chrono;
  return duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count();
}
bool view_only=false;
std::string token_file;

GDBusConnection* bus() {
  static GDBusConnection* c=[]{
    GDBusConnection* b=g_bus_get_sync(G_BUS_TYPE_SESSION,nullptr,nullptr);
    if (b) g_dbus_connection_set_exit_on_close(b,FALSE);
    return b;
  }();
  return c;
}
uint32_t prop(const char* iface,const char* name) {
  if (!bus()) return 0;
  GVariant* r=g_dbus_connection_call_sync(bus(),BUS,OBJ,"org.freedesktop.DBus.Properties","Get",g_variant_new("(ss)",iface,name),
    G_VARIANT_TYPE("(v)"),G_DBUS_CALL_FLAGS_NONE,5000,nullptr,nullptr);
  if (!r) return 0;
  GVariant* v=nullptr;
  g_variant_get(r,"(v)",&v);
  const uint32_t n=v&&g_variant_is_of_type(v,G_VARIANT_TYPE_UINT32)?g_variant_get_uint32(v):0;
  if (v) g_variant_unref(v);
  g_variant_unref(r);
  return n;
}
// the portal picks the desktop's part by its own XDG_CURRENT_DESKTOP, once. when the student signs out
// of one desktop and into another soon after, the old portal can live on and then shares nothing
uint32_t portal_pid() {                      // 0: it does not run (it starts when it is first asked)
  if (!bus()) return 0;
  GVariant* r=g_dbus_connection_call_sync(bus(),"org.freedesktop.DBus","/org/freedesktop/DBus","org.freedesktop.DBus","GetConnectionUnixProcessID",
    g_variant_new("(s)",BUS),G_VARIANT_TYPE("(u)"),G_DBUS_CALL_FLAGS_NONE,2000,nullptr,nullptr);
  uint32_t pid=0;
  if (r) {g_variant_get(r,"(u)",&pid); g_variant_unref(r);}
  return pid;
}
// false: it belongs to this desktop, or that cannot be told. of: the desktop it is from, may be ""
bool portal_foreign(uint32_t pid,std::string& of) {
  const char* here=std::getenv("XDG_CURRENT_DESKTOP");
  if (!pid||!here||!*here) return false;
  std::ifstream f("/proc/"+std::to_string(pid)+"/environ",std::ios::binary);
  if (!f) return false;
  std::string one;
  bool any=false;
  of.clear();
  while (std::getline(f,one,'\0')) {
    any=true;
    if (one.rfind("XDG_CURRENT_DESKTOP=",0)==0) of=one.substr(20);
  }
  if (!any) return false;
  auto parts=[](std::string s) {
    std::vector<std::string> v;
    std::transform(s.begin(),s.end(),s.begin(),[](unsigned char c){return (char)std::tolower(c);});
    for (size_t a=0;a<=s.size();) {
      const size_t b=std::min(s.find(':',a),s.size());
      if (b>a) v.push_back(s.substr(a,b-a));
      a=b+1;
    }
    return v;
  };
  const auto mine=parts(here);
  for (const auto& p:parts(of)) if (std::find(mine.begin(),mine.end(),p)!=mine.end()) return false;
  return true;
}
std::string wrong_portal;                    // the desktop it still belongs to, when it could not be put right; guarded by offer_mu
std::mutex offer_mu;
// with offer_mu. true: the portal is a new one now
bool renew_portal() {
  static int64_t last=-REFUSED_MS;
  std::string of;
  const uint32_t pid=portal_pid();
  wrong_portal.clear();
  if (!portal_foreign(pid,of)) return false;
  if (of.empty()) of="another session";
  wrong_portal=of;
  if (now_ms()-last<REFUSED_MS) return false;               // another one like it: do not fight over it
  last=now_ms();
  std::fprintf(stderr,"[share] the desktop's screen sharing service is still the one of %s: starting it again\n",of.c_str());
  GVariant* r=g_dbus_connection_call_sync(bus(),"org.freedesktop.systemd1","/org/freedesktop/systemd1","org.freedesktop.systemd1.Manager","RestartUnit",
    g_variant_new("(ss)","xdg-desktop-portal.service","replace"),nullptr,G_DBUS_CALL_FLAGS_NONE,5000,nullptr,nullptr);
  if (!r) return false;
  g_variant_unref(r);
  for (int i=0;i<60;i++) {
    const uint32_t now=portal_pid();
    if (now&&now!=pid) {
      if (!portal_foreign(now,of)) wrong_portal.clear();
      return true;
    }
    usleep(100000);
  }
  return false;
}
struct offer {uint32_t cast=0,desk=0,cursor=0;};    // versions; 0: not there
// what it can do is kept, "nothing" only for some seconds: it may be starting. fresh: look at it again
offer offered(bool fresh=false) {
  static offer o;
  static int64_t next=0;
  std::lock_guard<std::mutex> l(offer_mu);
  if ((o.cast||now_ms()<next)&&!fresh) return o;
  if (!renew_portal()&&o.cast) return o;
  offer x;
  if (prop(CAST,"AvailableSourceTypes")&1) {x.cast=std::max(1u,prop(CAST,"version")); x.cursor=prop(CAST,"AvailableCursorModes");}
  if (!view_only&&x.cast&&(prop(DESK,"AvailableDeviceTypes")&3)==3) x.desk=std::max(1u,prop(DESK,"version"));
  next=now_ms()+5000;
  return o=x;
}
// "" or the reason that helps more than what the portal says
std::string portal_trouble() {
  std::lock_guard<std::mutex> l(offer_mu);
  if (wrong_portal.empty()) return "";
  return "the desktop's screen sharing service is still the one of "+wrong_portal+": restart that computer, or run there: systemctl --user restart xdg-desktop-portal";
}

// ---- pipewire: one stream a monitor
struct pipe_stream {
  std::shared_ptr<share_view> view;
  pw_stream* s=nullptr;
  spa_hook hook{};
  spa_video_info_raw fmt{};
  std::atomic<bool>* broken=nullptr;
  std::condition_variable* fresh=nullptr;
};
void on_format(void* me,uint32_t id,const spa_pod* p) {
  auto* t=(pipe_stream*)me;
  if (!p||id!=SPA_PARAM_Format) return;
  uint32_t kind=0,sub=0;
  if (spa_format_parse(p,&kind,&sub)<0||kind!=SPA_MEDIA_TYPE_video||sub!=SPA_MEDIA_SUBTYPE_raw) return;
  if (spa_format_video_raw_parse(p,&t->fmt)<0) return;
  uint8_t mem[1024];
  spa_pod_builder b;
  spa_pod_builder_init(&b,mem,sizeof mem);
  const spa_pod* out[2];
  // memory this program can read; never a texture on the graphics card
  out[0]=(const spa_pod*)spa_pod_builder_add_object(&b,SPA_TYPE_OBJECT_ParamBuffers,SPA_PARAM_Buffers,
    SPA_PARAM_BUFFERS_dataType,SPA_POD_CHOICE_FLAGS_Int((1<<SPA_DATA_MemFd)|(1<<SPA_DATA_MemPtr)));
  out[1]=(const spa_pod*)spa_pod_builder_add_object(&b,SPA_TYPE_OBJECT_ParamMeta,SPA_PARAM_Meta,
    SPA_PARAM_META_type,SPA_POD_Id(SPA_META_VideoTransform),
    SPA_PARAM_META_size,SPA_POD_Int((int)sizeof(spa_meta_videotransform)));
  pw_stream_update_params(t->s,out,2);
}
void on_state(void* me,pw_stream_state,pw_stream_state now,const char* error) {
  auto* t=(pipe_stream*)me;
  if (now!=PW_STREAM_STATE_ERROR&&now!=PW_STREAM_STATE_UNCONNECTED) return;
  if (error) std::fprintf(stderr,"[share] pipewire: %s\n",error);
  *t->broken=true;
  t->fresh->notify_all();
}
void on_picture(void* me) {
  auto* t=(pipe_stream*)me;
  pw_buffer* b=nullptr;
  while (pw_buffer* n=pw_stream_dequeue_buffer(t->s)) {      // only the newest counts
    if (b) pw_stream_queue_buffer(t->s,b);
    b=n;
  }
  if (!b) return;
  const spa_data& d=b->buffer->datas[0];
  const int W=(int)t->fmt.size.width,H=(int)t->fmt.size.height;
  const bool swap=t->fmt.format==SPA_VIDEO_FORMAT_RGBx||t->fmt.format==SPA_VIDEO_FORMAT_RGBA;
  // an empty one only says that the pointer moved
  if (b->buffer->n_datas>0&&d.data&&d.chunk&&d.chunk->size>0&&!(d.chunk->flags&SPA_CHUNK_FLAG_CORRUPTED)&&W>0&&H>0&&W<=16384&&H<=16384) {
    const size_t stride=d.chunk->stride>0?(size_t)d.chunk->stride:(size_t)W*4,from=d.chunk->offset;
    if (stride>=(size_t)W*4&&from+stride*(size_t)(H-1)+(size_t)W*4<=d.maxsize) {
      int how=0;
      if (auto* m=(spa_meta_videotransform*)spa_buffer_find_meta_data(b->buffer,SPA_META_VideoTransform,sizeof(spa_meta_videotransform))) how=(int)m->transform&7;
      const int w=turn_swaps(how)?H:W,h=turn_swaps(how)?W:H;
      const uint8_t* raw=(const uint8_t*)d.data+from;
      std::lock_guard<std::mutex> l(t->view->mu);
      t->view->px.resize((size_t)w*h*4);
      for (int y=0;y<h;y++) {
        uint8_t* to=&t->view->px[(size_t)y*w*4];
        if (!how&&!swap) {std::memcpy(to,raw+(size_t)y*stride,(size_t)w*4); continue;}
        const turn_line k=turn_at(how,w,h,y);
        const uint8_t* p=raw+(ptrdiff_t)k.y*(ptrdiff_t)stride+(ptrdiff_t)k.x*4;
        const ptrdiff_t step=(ptrdiff_t)k.dy*(ptrdiff_t)stride+(ptrdiff_t)k.dx*4;
        for (int x=0;x<w;x++,to+=4) {
          to[0]=p[swap?2:0]; to[1]=p[1]; to[2]=p[swap?0:2]; to[3]=255;
          if (x+1<w) p+=step;
        }
      }
      t->view->w=w; t->view->h=h; t->view->seq++;
    }
  }
  pw_stream_queue_buffer(t->s,b);
  t->fresh->notify_all();
}
const pw_stream_events& stream_events() {
  static const pw_stream_events E=[]{
    pw_stream_events e{};
    e.version=PW_VERSION_STREAM_EVENTS;
    e.state_changed=on_state;
    e.param_changed=on_format;
    e.process=on_picture;
    return e;
  }();
  return E;
}
class pipe_link {
public:
  ~pipe_link() {close();}
  // fd: from the portal, owned from here on
  bool open(int fd,const share_views& v,std::atomic<bool>& broken,std::condition_variable& fresh) {
    static const bool once=(pw_init(nullptr,nullptr),true);
    (void)once;
    loop_=pw_thread_loop_new("ci-share",nullptr);
    ctx_=loop_?pw_context_new(pw_thread_loop_get_loop(loop_),nullptr,0):nullptr;
    if (!ctx_||pw_thread_loop_start(loop_)<0) {::close(fd); return false;}
    pw_thread_loop_lock(loop_);
    core_=pw_context_connect_fd(ctx_,fd,nullptr,0);           // closes fd, also when it fails
    bool ok=core_!=nullptr;
    for (const auto& one:v) {
      if (!ok) break;
      auto s=std::make_unique<pipe_stream>();
      s->view=one; s->broken=&broken; s->fresh=&fresh;
      s->s=pw_stream_new(core_,"computer-inspector",pw_properties_new(PW_KEY_MEDIA_TYPE,"Video",PW_KEY_MEDIA_CATEGORY,"Capture",
        PW_KEY_MEDIA_ROLE,"Screen",nullptr));
      if (!s->s) {ok=false; break;}
      pw_stream_add_listener(s->s,&s->hook,&stream_events(),s.get());
      uint8_t mem[1024];
      spa_pod_builder b;
      spa_pod_builder_init(&b,mem,sizeof mem);
      const spa_rectangle def{1920,1080},lo={1,1},hi={16384,16384};
      const spa_fraction any{0,1},fdef{60,1},flo{1,1},fhi{60,1};
      const spa_pod* p[1];
      p[0]=(const spa_pod*)spa_pod_builder_add_object(&b,SPA_TYPE_OBJECT_Format,SPA_PARAM_EnumFormat,
        SPA_FORMAT_mediaType,SPA_POD_Id(SPA_MEDIA_TYPE_video),
        SPA_FORMAT_mediaSubtype,SPA_POD_Id(SPA_MEDIA_SUBTYPE_raw),
        SPA_FORMAT_VIDEO_format,SPA_POD_CHOICE_ENUM_Id(5,SPA_VIDEO_FORMAT_BGRx,SPA_VIDEO_FORMAT_BGRx,SPA_VIDEO_FORMAT_BGRA,
          SPA_VIDEO_FORMAT_RGBx,SPA_VIDEO_FORMAT_RGBA),
        SPA_FORMAT_VIDEO_size,SPA_POD_CHOICE_RANGE_Rectangle(&def,&lo,&hi),
        SPA_FORMAT_VIDEO_framerate,SPA_POD_Fraction(&any),    // whenever something changed
        SPA_FORMAT_VIDEO_maxFramerate,SPA_POD_CHOICE_RANGE_Fraction(&fdef,&flo,&fhi));
      ok=pw_stream_connect(s->s,PW_DIRECTION_INPUT,one->node,(pw_stream_flags)(PW_STREAM_FLAG_AUTOCONNECT|PW_STREAM_FLAG_MAP_BUFFERS),p,1)>=0;
      on_.push_back(std::move(s));
    }
    pw_thread_loop_unlock(loop_);
    return ok;
  }
  void close() {
    if (!loop_) return;
    pw_thread_loop_lock(loop_);
    for (auto& s:on_) {spa_hook_remove(&s->hook); pw_stream_destroy(s->s);}
    if (core_) pw_core_disconnect(core_);
    pw_thread_loop_unlock(loop_);
    pw_thread_loop_stop(loop_);
    if (ctx_) pw_context_destroy(ctx_);
    pw_thread_loop_destroy(loop_);
    on_.clear(); core_=nullptr; ctx_=nullptr; loop_=nullptr;
  }
private:
  pw_thread_loop* loop_=nullptr;
  pw_context* ctx_=nullptr;
  pw_core* core_=nullptr;
  std::vector<std::unique_ptr<pipe_stream>> on_;
};

// ---- the portal session, on a thread of its own
class desk_share {
public:
  enum class st {off,starting,asking,on};
  ~desk_share() {
    {std::lock_guard<std::mutex> l(mu_); end_=true;}
    cv_.notify_all();
    if (th_.joinable()) th_.join();
    if (hand_.joinable()) hand_.join();
    for (auto& e:todo_) g_variant_unref(e.args);
  }
  bool begin(bool teacher,int ms,std::string& why) {
    std::unique_lock<std::mutex> l(mu_);
    used_=now_ms();
    if (state_==st::off) {
      const int64_t gone=used_-ended_;
      const int64_t rest=refused_?(teacher?5000:REFUSED_MS):(teacher?1000:15000);
      if (tried_&&!why_.empty()&&gone<rest) {why=why_; return false;}
      if (th_.joinable()) {l.unlock(); th_.join(); l.lock();}
      if (end_) return false;
      tried_=true; refused_=false; why_.clear(); state_=st::starting;
      th_=std::thread([this]{run();});
    }
    // a session that can restore the last answer asks nobody: a dialog shows as "still not on"
    cv_.wait_for(l,std::chrono::milliseconds(ms),[&]{return end_||state_==st::on||state_==st::off;});
    if (state_==st::on) return true;
    why=state_==st::off?why_:"the student has been asked to share the screen: choose Share on that computer, then open the view again";
    return false;
  }
  share_views views() {
    std::lock_guard<std::mutex> l(mu_);
    used_=now_ms();
    return state_==st::on&&!broken_?views_:share_views{};
  }
  bool input_on() {std::lock_guard<std::mutex> l(mu_); return state_==st::on&&(devices_&3)==3;}
  // waits until this monitor has a picture
  bool picture(const share_view& v,int ms) {
    const int64_t end=now_ms()+ms;
    for (;;) {
      {std::lock_guard<std::mutex> l(const_cast<share_view&>(v).mu); if (v.seq) return true;}
      if (broken_||now_ms()>=end) return false;
      std::unique_lock<std::mutex> l(mu_);
      cv_.wait_for(l,std::chrono::milliseconds(20));
    }
  }
  // one call of the mouse or keyboard. the portal works on several calls at a time and may swap
  // them, so that a key stays down: hand() sends the next one only when the last was answered
  void send(const char* method,const std::function<void(GVariantBuilder*)>& rest) {
    std::lock_guard<std::mutex> l(mu_);
    if (state_!=st::on||(devices_&3)!=3||end_) return;
    used_=now_ms();
    GVariantBuilder b;
    g_variant_builder_init(&b,G_VARIANT_TYPE_TUPLE);
    g_variant_builder_add(&b,"o",session_.c_str());
    g_variant_builder_add_value(&b,g_variant_new_array(G_VARIANT_TYPE("{sv}"),nullptr,0));
    rest(&b);
    GVariant* args=g_variant_ref_sink(g_variant_builder_end(&b));
    const bool move=std::strcmp(method,"NotifyPointerMotionAbsolute")==0;
    if (move&&!todo_.empty()&&std::strcmp(todo_.back().method,"NotifyPointerMotion")==0) {      // the rest of an earlier move
      g_variant_unref(todo_.back().args);
      todo_.pop_back();
    }
    if (move&&!todo_.empty()&&todo_.back().move) {          // only where it ends up counts
      g_variant_unref(todo_.back().args);
      todo_.back().args=args;
    } else todo_.push_back({method,args,move});
    if (!hand_.joinable()) hand_=std::thread([this]{hand();});
    cv_.notify_all();
  }

private:
  struct event {const char* method; GVariant* args; bool move;};
  void hand() {
    for (;;) {
      event e;
      {
        std::unique_lock<std::mutex> l(mu_);
        cv_.wait(l,[&]{return end_||!todo_.empty();});
        if (end_) return;
        e=todo_.front();
        todo_.pop_front();
      }
      GError* bad=nullptr;
      if (GVariant* r=g_dbus_connection_call_sync(bus(),BUS,OBJ,DESK,e.method,e.args,nullptr,G_DBUS_CALL_FLAGS_NONE,1000,nullptr,&bad)) g_variant_unref(r);
      g_variant_unref(e.args);
      if (bad) {
        if (!told_) std::fprintf(stderr,"[share] %s: %s\n",e.method,bad->message);
        told_=true;
        g_error_free(bad);
      }
    }
  }
  struct answer {bool come=false; uint32_t code=2; GVariant* all=nullptr;};
  void run() {
    GMainContext* ctx=g_main_context_new();
    g_main_context_push_thread_default(ctx);
    pipe_link pipe;
    std::string why;
    bool no=false;
    if (session(ctx,pipe,why,no)) {
      std::fprintf(stderr,"[share] the desktop shares this screen (%zu monitor(s)%s)\n",views_.size(),(devices_&3)==3?", mouse and keyboard":"");
      {std::lock_guard<std::mutex> l(mu_); state_=st::on;}
      cv_.notify_all();
      wayland_link look;
      const bool see=look.open();
      for (;;) {
        turn(ctx);
        // the portal goes on with the size a monitor had at first and refuses places outside it. so
        // begin again when one was turned, zoomed or moved: with the token nobody is asked
        if (see&&(!look.pump()||moved(look))) break;
        std::unique_lock<std::mutex> l(mu_);
        if (closed_||broken_) why="the desktop stopped sharing the screen";    // not again at once
        if (end_||closed_||broken_||now_ms()-used_>IDLE_MS) break;
        cv_.wait_for(l,std::chrono::milliseconds(200),[&]{return end_.load();});
      }
    } else std::fprintf(stderr,"[share] %s\n",why.c_str());
    std::string s;
    {
      std::lock_guard<std::mutex> l(mu_);
      s.swap(session_);
      views_.clear(); devices_=0;
    }
    pipe.close();
    if (closed_sub_) {g_dbus_connection_signal_unsubscribe(bus(),closed_sub_); closed_sub_=0;}
    if (!s.empty()&&!closed_)
      if (GVariant* r=g_dbus_connection_call_sync(bus(),BUS,s.c_str(),"org.freedesktop.portal.Session","Close",nullptr,nullptr,
          G_DBUS_CALL_FLAGS_NONE,2000,nullptr,nullptr)) g_variant_unref(r);
    turn(ctx);
    g_main_context_pop_thread_default(ctx);
    g_main_context_unref(ctx);
    {
      std::lock_guard<std::mutex> l(mu_);
      state_=st::off; why_=why; refused_=no; ended_=now_ms();
    }
    cv_.notify_all();
  }
  bool moved(const wayland_link& look) {
    std::lock_guard<std::mutex> l(mu_);
    for (const auto& m:look.screens()) for (const auto& v:views_)
      if (m.id==v->id&&m.lw>0&&v->lw>0&&(m.lw!=v->lw||m.lh!=v->lh||m.x!=v->x||m.y!=v->y)) return true;
    return false;
  }
  static void turn(GMainContext* c) {while (g_main_context_iteration(c,FALSE)) {}}

  bool session(GMainContext* ctx,pipe_link& pipe,std::string& why,bool& no) {
    closed_=false; broken_=false;
    const offer has=bus()?offered(true):offer{};
    if (!has.cast) {why=portal_trouble(); if (why.empty()) why="this desktop has no screen sharing portal"; return false;}
    const bool desk=has.desk!=0;
    const char* by=desk?DESK:CAST;
    auto failed=[&](const char* at,const answer& a) {
      if (a.come&&a.code==1) {no=true; why="the student did not allow it";}
      else if (!a.come&&end_) why="the agent is ending";
      else if (!a.come) {no=true; why="nobody answered on that computer";}
      else {why=portal_trouble(); if (why.empty()) why=std::string("the desktop refused to share the screen (")+at+")";}
      if (a.all) g_variant_unref(a.all);
      return false;
    };
    // 1: the session
    GVariantBuilder o;
    g_variant_builder_init(&o,G_VARIANT_TYPE_VARDICT);
    g_variant_builder_add(&o,"{sv}","session_handle_token",g_variant_new_string(token("s").c_str()));
    answer a=ask(ctx,by,"CreateSession",nullptr,false,&o,10000);
    if (!a.come||a.code) return failed("CreateSession",a);
    const char* h=nullptr;
    std::string s;
    if (g_variant_lookup(a.all,"session_handle","&s",&h)&&h) s=h;
    g_variant_unref(a.all);
    if (s.empty()||!g_variant_is_object_path(s.c_str())) {why="the desktop gave no session"; return false;}
    {std::lock_guard<std::mutex> l(mu_); session_=s;}
    closed_sub_=g_dbus_connection_signal_subscribe(bus(),BUS,"org.freedesktop.portal.Session","Closed",s.c_str(),nullptr,G_DBUS_SIGNAL_FLAGS_NONE,
      [](GDBusConnection*,const char*,const char*,const char*,const char*,GVariant*,void* me) {((desk_share*)me)->closed_=true;},this,nullptr);
    const std::string old=load_token();
    auto lasting=[&](GVariantBuilder* b) {   // asked once, not every time
      g_variant_builder_add(b,"{sv}","persist_mode",g_variant_new_uint32(2));
      if (!old.empty()) g_variant_builder_add(b,"{sv}","restore_token",g_variant_new_string(old.c_str()));
    };
    // 2: the mouse and keyboard
    if (desk) {
      g_variant_builder_init(&o,G_VARIANT_TYPE_VARDICT);
      g_variant_builder_add(&o,"{sv}","types",g_variant_new_uint32(3));
      if (has.desk>=2) lasting(&o);
      a=ask(ctx,DESK,"SelectDevices",s.c_str(),false,&o,10000);
      if (!a.come||a.code) return failed("SelectDevices",a);
      g_variant_unref(a.all);
    }
    // 3: whole monitors, all that the student chooses
    g_variant_builder_init(&o,G_VARIANT_TYPE_VARDICT);
    g_variant_builder_add(&o,"{sv}","types",g_variant_new_uint32(1));
    g_variant_builder_add(&o,"{sv}","multiple",g_variant_new_boolean(TRUE));
    if (has.cursor&2) g_variant_builder_add(&o,"{sv}","cursor_mode",g_variant_new_uint32(2));   // drawn into the picture
    if (!desk&&has.cast>=4) lasting(&o);
    a=ask(ctx,CAST,"SelectSources",s.c_str(),false,&o,10000);
    if (!a.come||a.code) return failed("SelectSources",a);
    g_variant_unref(a.all);
    // 4: the question to the student, unless the desktop remembers the answer
    {std::lock_guard<std::mutex> l(mu_); state_=st::asking;}
    g_variant_builder_init(&o,G_VARIANT_TYPE_VARDICT);
    a=ask(ctx,by,"Start",s.c_str(),true,&o,ASK_MS);
    if (!a.come||a.code) return failed("Start",a);
    const char* t=nullptr;
    if (g_variant_lookup(a.all,"restore_token","&s",&t)&&t) save_token(t);
    uint32_t dev=0;
    if (desk) g_variant_lookup(a.all,"devices","u",&dev);
    share_views v;
    if (GVariant* list=g_variant_lookup_value(a.all,"streams",G_VARIANT_TYPE("a(ua{sv})"))) {
      GVariantIter it;
      g_variant_iter_init(&it,list);
      uint32_t node=0;
      GVariant* d=nullptr;
      while (g_variant_iter_next(&it,"(u@a{sv})",&node,&d)) {
        auto one=std::make_shared<share_view>();
        one->node=node;
        gint32 p=0,q=0;
        if (g_variant_lookup(d,"position","(ii)",&p,&q)) {one->x=p; one->y=q;}
        if (g_variant_lookup(d,"size","(ii)",&p,&q)) {one->lw=p; one->lh=q;}
        g_variant_unref(d);
        v.push_back(one);
      }
      g_variant_unref(list);
    }
    g_variant_unref(a.all);
    const auto now=list_screens();           // the place can change later, the name does not
    for (auto& one:v) for (const auto& s:now) if (s.x==one->x&&s.y==one->y) one->id=s.id;
    if (v.empty()) {why="the student shared no monitor"; no=true; return false;}
    // 5: the pictures
    GUnixFDList* fds=nullptr;
    GError* e=nullptr;
    GVariant* r=g_dbus_connection_call_with_unix_fd_list_sync(bus(),BUS,OBJ,CAST,"OpenPipeWireRemote",
      g_variant_new("(o@a{sv})",s.c_str(),g_variant_new_array(G_VARIANT_TYPE("{sv}"),nullptr,0)),G_VARIANT_TYPE("(h)"),
      G_DBUS_CALL_FLAGS_NONE,10000,nullptr,&fds,nullptr,&e);
    int fd=-1;
    if (r) {
      gint32 i=0;
      g_variant_get(r,"(h)",&i);
      if (fds) fd=g_unix_fd_list_get(fds,i,nullptr);          // a copy, close-on-exec
      g_variant_unref(r);
    }
    if (fds) g_object_unref(fds);
    if (fd<0) {why=std::string("the desktop gave no pictures: ")+(e?e->message:"no connection"); if (e) g_error_free(e); return false;}
    if (!pipe.open(fd,v,broken_,cv_)) {why="cannot connect to pipewire"; return false;}
    std::lock_guard<std::mutex> l(mu_);
    views_=v; devices_=dev;
    return true;
  }

  static std::string token(const char* what) {
    static std::atomic<int> n{0};
    return "ci_"+std::string(what)+std::to_string(getpid())+"_"+std::to_string(++n);
  }
  // a portal method answers with a signal of its own. session: nullptr for CreateSession;
  // window: Start has a "parent window" between the session and the options. takes over o
  answer ask(GMainContext* ctx,const char* iface,const char* method,const char* session,bool window,GVariantBuilder* o,int64_t ms) {
    answer a;
    const std::string tok=token("r");
    g_variant_builder_add(o,"{sv}","handle_token",g_variant_new_string(tok.c_str()));
    std::string me=g_dbus_connection_get_unique_name(bus())+1;
    std::replace(me.begin(),me.end(),'.','_');
    const std::string path="/org/freedesktop/portal/desktop/request/"+me+"/"+tok;
    const guint sub=g_dbus_connection_signal_subscribe(bus(),BUS,"org.freedesktop.portal.Request","Response",path.c_str(),nullptr,G_DBUS_SIGNAL_FLAGS_NONE,
      [](GDBusConnection*,const char*,const char*,const char*,const char*,GVariant* v,void* p) {
        auto* a=(answer*)p;
        if (a->come||!g_variant_is_of_type(v,G_VARIANT_TYPE("(ua{sv})"))) return;
        g_variant_get(v,"(u@a{sv})",&a->code,&a->all);
        a->come=true;
      },&a,nullptr);
    GVariant* opts=g_variant_builder_end(o);
    GVariant* args=!session?g_variant_new("(@a{sv})",opts):window?g_variant_new("(os@a{sv})",session,"",opts):g_variant_new("(o@a{sv})",session,opts);
    GError* e=nullptr;
    GVariant* r=g_dbus_connection_call_sync(bus(),BUS,OBJ,iface,method,args,nullptr,G_DBUS_CALL_FLAGS_NONE,10000,nullptr,&e);
    if (!r) {
      std::fprintf(stderr,"[share] %s: %s\n",method,e?e->message:"failed");
      if (e) g_error_free(e);
      a.come=true; a.code=2;
    } else g_variant_unref(r);
    const int64_t end=now_ms()+ms;
    while (!a.come&&!end_&&!closed_&&now_ms()<end) {
      turn(ctx);
      if (a.come) break;
      std::unique_lock<std::mutex> l(mu_);
      cv_.wait_for(l,std::chrono::milliseconds(50),[&]{return end_.load();});
    }
    g_dbus_connection_signal_unsubscribe(bus(),sub);
    if (!a.come&&closed_) {a.come=true; a.code=1;}
    if (!a.come)                             // takes the question off the screen
      if (GVariant* c=g_dbus_connection_call_sync(bus(),BUS,path.c_str(),"org.freedesktop.portal.Request","Close",nullptr,nullptr,
          G_DBUS_CALL_FLAGS_NONE,2000,nullptr,nullptr)) g_variant_unref(c);
    return a;
  }

  static std::string load_token() {
    std::ifstream f(token_file);
    std::string s;
    std::getline(f,s);
    return s.size()<4096&&g_utf8_validate(s.c_str(),(gssize)s.size(),nullptr)?s:std::string();
  }
  // works once: the desktop gives a new one with every session
  static void save_token(const std::string& t) {
    if (token_file.empty()) return;
    const std::string tmp=token_file+".new";
    const int fd=::open(tmp.c_str(),O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC,0600);
    if (fd<0) return;
    const bool ok=::write(fd,t.data(),t.size())==(ssize_t)t.size();
    ::close(fd);
    if (!ok||std::rename(tmp.c_str(),token_file.c_str())!=0) ::unlink(tmp.c_str());
  }

  std::mutex mu_;                            // guards what is below, but not the atomics
  std::condition_variable cv_;
  std::thread th_;
  st state_=st::off;
  std::string why_,session_;
  bool tried_=false,refused_=false;
  int64_t used_=0,ended_=0;
  share_views views_;
  uint32_t devices_=0;
  std::deque<event> todo_;                   // for hand_
  std::thread hand_;
  bool told_=false;                          // hand_ only
  std::atomic<bool> end_{false},closed_{false},broken_{false};
  guint closed_sub_=0;                       // its thread only
};
desk_share& share() {static desk_share s; return s;}
}

void share_setup(bool v,const std::string& f) {view_only=v; token_file=f;}
bool share_offered() {return offered().cast!=0;}
bool share_can_input() {return offered().desk!=0;}
bool share_begin(bool teacher,int ms,std::string& why) {return share().begin(teacher,ms,why);}
share_views share_get() {return share().views();}
bool share_input_on() {return share().input_on();}

std::shared_ptr<share_view> share_pick(const share_views& v) {
  if (v.size()==1) return v[0];
  const auto all=list_screens();
  const screen_info* p=pick_screen(all);
  for (const auto& s:v) if (p&&s->id==p->id) return s;
  return nullptr;                            // the student did not share that one
}

bool share_grab(std::vector<uint8_t>& rgb,int& w,int& h) {
  std::string why;
  if (!share().begin(false,3000,why)) return false;
  const share_views v=share().views();
  if (v.empty()) return false;
  // one monitor in its own pixels, several as they lie on the desktop now
  struct spot {int x,y,w,h;};
  std::vector<spot> at;
  const auto all=v.size()>1?list_screens():std::vector<screen_info>{};
  int x0=0,y0=0,x1=0,y1=0;
  for (size_t i=0;i<v.size();i++) {
    share_view& s=*v[i];
    if (!share().picture(s,3000)) return false;
    std::lock_guard<std::mutex> l(s.mu);
    spot k{0,0,s.w,s.h};
    if (v.size()>1) {
      k={s.x,s.y,s.lw?s.lw:s.w,s.lh?s.lh:s.h};
      for (const auto& m:all) if (m.id==s.id&&m.lw>0&&m.lh>0) k={m.x,m.y,m.lw,m.lh};
    }
    at.push_back(k);
    if (!i) {x0=k.x; y0=k.y; x1=k.x+k.w; y1=k.y+k.h;}
    x0=std::min(x0,k.x); y0=std::min(y0,k.y); x1=std::max(x1,k.x+k.w); y1=std::max(y1,k.y+k.h);
  }
  w=x1-x0; h=y1-y0;
  if (w<1||h<1||w>32768||h>32768) return false;
  rgb.assign((size_t)w*h*3,0);
  for (size_t n=0;n<v.size();n++) {
    share_view& s=*v[n];
    std::lock_guard<std::mutex> l(s.mu);
    const int lw=at[n].w,lh=at[n].h,x=at[n].x-x0,y=at[n].y-y0;
    for (int j=0;j<lh;j++) {
      const uint8_t* row=&s.px[(size_t)((int64_t)j*s.h/lh)*s.w*4];
      uint8_t* to=&rgb[((size_t)(y+j)*w+x)*3];
      for (int i=0;i<lw;i++,to+=3) {
        const uint8_t* q=row+(size_t)((int64_t)i*s.w/lw)*4;
        to[0]=q[2]; to[1]=q[1]; to[2]=q[0];
      }
    }
  }
  return true;
}

void share_move(uint32_t node,double x,double y) {
  share().send("NotifyPointerMotionAbsolute",[=](GVariantBuilder* b) {
    g_variant_builder_add(b,"u",node); g_variant_builder_add(b,"d",x); g_variant_builder_add(b,"d",y);
  });
}
void share_nudge(double dx,double dy) {
  share().send("NotifyPointerMotion",[=](GVariantBuilder* b) {g_variant_builder_add(b,"d",dx); g_variant_builder_add(b,"d",dy);});
}
void share_button(int code,bool down) {
  share().send("NotifyPointerButton",[=](GVariantBuilder* b) {g_variant_builder_add(b,"i",code); g_variant_builder_add(b,"u",down?1u:0u);});
}
void share_wheel(int dx,int dy) {
  static std::mutex mu;
  static int rx=0,ry=0;                      // parts of a notch
  std::lock_guard<std::mutex> l(mu);
  auto axis=[](uint32_t a,int v,int& rest) {
    rest+=v;
    const int n=rest/120;
    rest-=n*120;
    if (n) share().send("NotifyPointerAxisDiscrete",[=](GVariantBuilder* b) {g_variant_builder_add(b,"u",a); g_variant_builder_add(b,"i",n);});
  };
  axis(0,-dy,ry);                            // down is positive
  axis(1,dx,rx);
}
void share_key(int code,bool down) {
  share().send("NotifyKeyboardKeycode",[=](GVariantBuilder* b) {g_variant_builder_add(b,"i",code); g_variant_builder_add(b,"u",down?1u:0u);});
}
