// kwin runs the script below. it sends the windows, and the answer says which to minimize or bring
// back; then it sends them again. the answer is held until the agent wants to know, so nothing
// runs in between. when nobody asks any more the script is told to end and taken out. if the agent
// is gone, its call fails and the script stays silent
#include "focus_kwin.hpp"
#include "json.hpp"
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <gio/gio.h>
#include <mutex>
#include <thread>
#include <unistd.h>
#include <utility>
using json=nlohmann::json;

namespace {
constexpr const char* KWIN="org.kde.KWin";
constexpr const char* SCRIPTING="org.kde.kwin.Scripting";
constexpr const char* PLUGIN="computer-inspector-focus";
constexpr const char* PATH="/ComputerInspector/Focus";
constexpr const char* IFACE="org.computerinspector.Focus";
constexpr int TRIES=5;
constexpr size_t MAX_TEXT=4u<<20;

// plasma 6 has windowList, plasma 5 clientList
const char SCRIPT[]=R"JS((function () {
  var known = [], count = 0;
  function all() { return workspace.windowList ? workspace.windowList() : workspace.clientList(); }
  function key(w) {
    var s = "" + w.internalId;
    if (/[0-9a-f]{8}-[0-9a-f]{4}/i.test(s)) return s;
    for (var i = 0; i < known.length; i++) if (known[i].w === w) return known[i].k;
    known.push({ w: w, k: "n" + (++count) });
    return "n" + count;
  }
  function windows() {
    var o = [], l = all();
    for (var i = 0; i < l.length; i++) {
      var w = l[i];
      if (!w || w.deleted || w.minimized || w.specialWindow || !(w.normalWindow || w.dialog || w.utility)) continue;
      o.push({ id: key(w), pid: w.pid || 0, cls: "" + (w.resourceClass || ""), app: "" + (w.desktopFileName || "") });
    }
    return o;
  }
  function put(ids, away) {
    var l = all();
    for (var n = 0; n < ids.length; n++)
      for (var i = 0; i < l.length; i++)
        if (l[i] && key(l[i]) === ids[n]) { l[i].minimized = away; break; }
  }
  function look() {
    callDBus("@NAME@", "@PATH@", "@IFACE@", "Look", JSON.stringify(windows()), function (a) {
      var c = JSON.parse(a);
      if (c.end) return;
      put(c.hide || [], true);
      put(c.show || [], false);
      look();
    });
  }
  look();
})();
)JS";

class kwin {
public:
  ~kwin() {
    {std::lock_guard<std::mutex> l(mu_); end_=true;}
    if (ctx_) g_main_context_wakeup(ctx_);
    if (th_.joinable()) th_.join();
    if (bus_) g_object_unref(bus_);
    if (ctx_) g_main_context_unref(ctx_);
  }
  // a connection of its own, so that nobody else's main loop is needed
  bool open() {
    if (bus_) return true;
    gchar* at=g_dbus_address_get_for_bus_sync(G_BUS_TYPE_SESSION,nullptr,nullptr);
    if (!at) return false;
    bus_=g_dbus_connection_new_for_address_sync(at,(GDBusConnectionFlags)(G_DBUS_CONNECTION_FLAGS_AUTHENTICATION_CLIENT|G_DBUS_CONNECTION_FLAGS_MESSAGE_BUS_CONNECTION),
      nullptr,nullptr,nullptr);
    g_free(at);
    if (!bus_) return false;
    g_dbus_connection_set_exit_on_close(bus_,FALSE);
    return true;
  }
  bool here() {
    if (!open()) return false;
    GVariant* r=call("/Scripting",SCRIPTING,"isScriptLoaded",g_variant_new("(s)",PLUGIN));
    if (r) g_variant_unref(r);
    return r!=nullptr;
  }
  // gives the orders and returns the windows as they are after them. false: kwin does not answer
  bool ask(const json& orders,json& windows) {
    std::unique_lock<std::mutex> one(turn_);
    for (int i=0;i<2;i++) {                  // again if kwin was started anew meanwhile
      if (!loaded_&&!load()) return false;
      std::unique_lock<std::mutex> l(mu_);
      used_=now();
      if (!cv_.wait_for(l,std::chrono::milliseconds(1500),[&]{return held_!=nullptr;})) {l.unlock(); unload(); continue;}
      reply(orders.dump());
      if (!cv_.wait_for(l,std::chrono::milliseconds(1500),[&]{return held_!=nullptr;})) {l.unlock(); unload(); continue;}
      windows=json::parse(state_,nullptr,false);
      used_=now();
      return windows.is_array();
    }
    return false;
  }

private:
  static int64_t now() {return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();}
  GVariant* call(const char* path,const char* iface,const char* method,GVariant* args) {
    return g_dbus_connection_call_sync(bus_,KWIN,path,iface,method,args,nullptr,G_DBUS_CALL_FLAGS_NO_AUTO_START,1500,nullptr,nullptr);
  }
  // with mu_
  void reply(const std::string& s) {
    if (!held_) return;
    g_dbus_method_invocation_return_value(held_,g_variant_new("(s)",s.c_str()));
    held_=nullptr;
  }
  std::string owner() {
    std::string o;
    if (GVariant* r=g_dbus_connection_call_sync(bus_,"org.freedesktop.DBus","/org/freedesktop/DBus","org.freedesktop.DBus","GetNameOwner",g_variant_new("(s)",KWIN),
        G_VARIANT_TYPE("(s)"),G_DBUS_CALL_FLAGS_NONE,1000,nullptr,nullptr)) {
      const char* s=nullptr;
      g_variant_get(r,"(&s)",&s);
      o=s; g_variant_unref(r);
    }
    return o;
  }
  bool serve() {
    if (ctx_) return true;
    static const char XML[]="<node><interface name='org.computerinspector.Focus'><method name='Look'><arg type='s' direction='in'/><arg type='s' direction='out'/></method></interface></node>";
    GDBusNodeInfo* n=g_dbus_node_info_new_for_xml(XML,nullptr);
    if (!n) return false;
    static const GDBusInterfaceVTable V={&kwin::come,nullptr,nullptr,{nullptr}};
    ctx_=g_main_context_new();
    g_main_context_push_thread_default(ctx_);          // its calls are handled on th_
    const guint id=g_dbus_connection_register_object(bus_,PATH,n->interfaces[0],&V,this,nullptr,nullptr);
    g_main_context_pop_thread_default(ctx_);
    g_dbus_node_info_unref(n);
    if (!id) {g_main_context_unref(ctx_); ctx_=nullptr; return false;}
    th_=std::thread([this]{run();});
    return true;
  }
  static void come(GDBusConnection*,const gchar* from,const gchar*,const gchar*,const gchar*,GVariant* args,GDBusMethodInvocation* inv,gpointer me) {
    auto* k=(kwin*)me;
    const char* s=nullptr;
    g_variant_get(args,"(&s)",&s);
    std::lock_guard<std::mutex> l(k->mu_);
    // any program of the student could call this: only kwin is believed
    if (!from||k->owner_!=from||k->end_||std::strlen(s)>MAX_TEXT) {
      g_dbus_method_invocation_return_dbus_error(inv,"org.freedesktop.DBus.Error.AccessDenied","not for you");
      return;
    }
    k->reply("{\"end\":true}");              // an older one still waits
    k->held_=inv;
    k->state_=s;
    k->cv_.notify_all();
  }
  void run() {
    g_main_context_push_thread_default(ctx_);
    GSource* tick=g_timeout_source_new(1000);          // wakes it up to look at the time
    g_source_set_callback(tick,[](gpointer)->gboolean {return G_SOURCE_CONTINUE;},nullptr,nullptr);
    g_source_attach(tick,ctx_);
    for (;;) {
      g_main_context_iteration(ctx_,TRUE);
      bool stop;
      {std::lock_guard<std::mutex> l(mu_); stop=end_;}
      if (stop) {unload(); break;}
      std::unique_lock<std::mutex> one(turn_,std::try_to_lock);
      if (!one||!loaded_) continue;
      bool idle;
      {std::lock_guard<std::mutex> l(mu_); idle=now()-used_>5000;}         // focus mode is over
      if (idle) unload();
    }
    g_source_destroy(tick); g_source_unref(tick);
    g_main_context_pop_thread_default(ctx_);
  }
  bool load() {
    if (!serve()) return false;
    const char* dir=std::getenv("XDG_RUNTIME_DIR");
    std::string file=std::string(dir&&*dir?dir:"/tmp")+"/ci-focus-XXXXXX",js=SCRIPT;
    const std::pair<std::string,std::string> names[]={{"@NAME@",g_dbus_connection_get_unique_name(bus_)},{"@PATH@",PATH},{"@IFACE@",IFACE}};
    for (const auto& [a,b]:names) js.replace(js.find(a),a.size(),b);
    const int fd=mkstemp(file.data());
    if (fd<0) return false;
    const bool all=write(fd,js.data(),js.size())==(ssize_t)js.size();
    close(fd);
    {std::lock_guard<std::mutex> l(mu_); owner_=owner(); used_=now();}
    take_out();                              // of an agent that was killed
    // kwin numbers scripts by how many there are, so after one was taken out a new one can get the
    // number of another, and "run" goes to that one. with ours left in, the next try gets the next number
    bool in=false,runs=false;
    for (int t=0;t<TRIES&&all&&!runs;t++) {
      int id=-1;
      if (GVariant* r=call("/Scripting",SCRIPTING,"loadScript",g_variant_new("(ss)",file.c_str(),plugin(t).c_str()))) {
        if (g_variant_is_of_type(r,G_VARIANT_TYPE("(i)"))) g_variant_get(r,"(i)",&id);
        g_variant_unref(r);
      }
      if (id<0) break;
      in=true;
      bool ran=false;
      for (const std::string& p:{"/Scripting/Script"+std::to_string(id),"/"+std::to_string(id)})       // plasma 6, plasma 5
        if (!ran)
          if (GVariant* r=call(p.c_str(),"org.kde.kwin.Script","run",nullptr)) {g_variant_unref(r); ran=true;}
      if (!ran) continue;                    // kwin reads the file only now, on its own time
      std::unique_lock<std::mutex> l(mu_);
      runs=cv_.wait_for(l,std::chrono::milliseconds(700),[&]{return held_!=nullptr;});
    }
    unlink(file.c_str());
    loaded_=true;                            // unload() has something to do either way
    if (!runs) {
      unload();
      if (!told_) std::fprintf(stderr,"[focus] kwin did not run the script (%s)\n",in?"no answer":"not loaded");
      told_=true;
    }
    return runs;
  }
  void unload() {
    {std::lock_guard<std::mutex> l(mu_); reply("{\"end\":true}");}
    take_out();
    loaded_=false;
  }
  static std::string plugin(int n) {return n?PLUGIN+("-"+std::to_string(n+1)):std::string(PLUGIN);}
  void take_out() {
    for (int t=0;t<TRIES;t++)
      if (GVariant* r=call("/Scripting",SCRIPTING,"unloadScript",g_variant_new("(s)",plugin(t).c_str()))) g_variant_unref(r);
  }
  std::mutex turn_;                          // one ask() at a time; before mu_
  std::mutex mu_;
  std::condition_variable cv_;
  GDBusConnection* bus_=nullptr;
  GMainContext* ctx_=nullptr;
  std::thread th_;
  GDBusMethodInvocation* held_=nullptr;      // kwin waits for this answer
  std::string state_,owner_;
  int64_t used_=0;
  bool end_=false,loaded_=false,told_=false;
};
kwin& it() {static kwin k; return k;}
}

bool kwin_here() {
  const char* d=std::getenv("XDG_CURRENT_DESKTOP");
  return d&&(":"+std::string(d)+":").find(":KDE:")!=std::string::npos&&it().here();
}
std::vector<kwin_window> kwin_windows() {
  std::vector<kwin_window> v;
  json w;
  if (!it().ask(json::object(),w)) return v;
  for (const auto& x:w) {
    if (!x.is_object()||!x.contains("id")||!x["id"].is_string()||!x.contains("pid")||!x["pid"].is_number_integer()) continue;
    auto text=[&](const char* k){return x.contains(k)&&x[k].is_string()?x[k].get<std::string>():std::string();};
    v.push_back({x["id"].get<std::string>(),text("cls"),text("app"),x["pid"].get<int>()});
  }
  return v;
}
void kwin_minimize(const std::string& id,bool away) {
  json w;
  it().ask(json{{away?"hide":"show",json::array({id})}},w);
}
