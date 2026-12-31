// the full view and the teacher's input on gnome and kde, on top of share_portal
#include "feed.hpp"
#include "input_linux.hpp"
#include "share_portal.hpp"
#include "wayland_link.hpp"
#include <chrono>
#include <cstring>
#include <mutex>
#include <thread>

namespace {
class portal_feed: public screen_feed {
public:
  bool open(int,canvas& c,crew& k,std::string& why) override {
    if (!share_begin(true,3000,why)) return false;
    if (!pick()) {why="that monitor is not shared: the student chose others"; return false;}
    for (int i=0;i<150;i++) {
      if (take(c,k)==got::fresh) return true;
      std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }
    why="the desktop gave no picture";
    return false;
  }
  got take(canvas& c,crew& k) override {
    if (share_get().empty()) {               // the student ended it, or the session was closed
      view_.reset();
      std::string why;
      if (!share_begin(false,0,why)) return got::unavailable;
    }
    if (!view_&&!pick()) return got::unavailable;
    share_view& s=*view_;
    std::lock_guard<std::mutex> l(s.mu);
    if (!s.seq||s.seq==seen_) return got::same;
    seen_=s.seq;
    const bool all=c.size(s.w,s.h);
    std::mutex m;
    k.lines(0,c.h,[&](int a,int b) {
      const size_t n=(size_t)c.w*4;
      int lo=c.h,hi=0;
      for (int y=a;y<b;y++) {
        const uint8_t* from=&s.px[(size_t)y*s.w*4];
        uint8_t* to=&c.px[(size_t)y*n];
        if (!all&&std::memcmp(to,from,n)==0) continue;
        std::memcpy(to,from,n);
        lo=std::min(lo,y); hi=y+1;
      }
      if (lo<hi) {std::lock_guard<std::mutex> g(m); c.touch(lo,hi);}
    });
    return got::fresh;
  }
  std::string name() const override {return "desktop portal + pipewire";}
private:
  bool pick() {view_=share_pick(share_get()); seen_=0; return view_!=nullptr;}
  std::shared_ptr<share_view> view_;
  uint64_t seen_=0;
};

class portal_input: public input_sink {
public:
  portal_input() {if (!l_.open()) dead_=true;}
  bool ok() override {return !dead_&&l_.pump();}       // the sharing may end and begin again meanwhile
  void move(int x,int y) override {
    const auto s=share_pick(share_get());
    if (!s) return;
    int w,h,lw,lh;
    {std::lock_guard<std::mutex> l(s->mu); w=s->w&~1; h=s->h&~1; lw=s->lw?s->lw:s->w; lh=s->lh?s->lh:s->h;}
    // turned or zoomed since the sharing began: the size it has now
    for (const auto& m:l_.screens()) if (m.id==s->id&&m.lw>0&&m.lh>0) {lw=m.lw; lh=m.lh;}
    if (w<2||h<2) return;
    // the middle of the pixel meant, in the desktop's own units
    const double px=(double)(((int64_t)x*(w-1)+32767)/65535)+0.5,py=(double)(((int64_t)y*(h-1)+32767)/65535)+0.5;
    share_move(s->node,px*lw/w,py*lh/h);
  }
  void button(int code,bool down) override {share_button(code,down);}
  void wheel(int dx,int dy) override {share_wheel(dx,dy);}
  void key(int code,bool down) override {share_key(code,down);}
private:
  wayland_link l_;                           // tells the monitors as they are now
  bool dead_=false;
};
}

std::unique_ptr<screen_feed> make_portal_feed() {
  if (!share_offered()) return nullptr;
  return std::make_unique<portal_feed>();
}
std::unique_ptr<input_sink> make_portal_input() {
  if (!share_can_input()) return nullptr;
  return std::make_unique<portal_input>();
}
