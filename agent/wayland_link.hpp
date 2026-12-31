#pragma once
#include <cstdint>
#include <map>
#include <memory>
#include <string>
#include <vector>
#include <wayland-client.h>
#include "screens.hpp"
struct zxdg_output_v1;
struct zxdg_output_manager_v1;

// a connection to the wayland compositor, with what it offers. one thread at a time
class wayland_link {
public:
  struct monitor {
    wl_output* out=nullptr;
    uint32_t id=0;
    std::string name;
    int x=0,y=0;                             // place on the desktop
    int w=0,h=0;                             // pixels, as the student sees it (upright)
    int lx=0,ly=0,lw=0,lh=0;                 // place and size after the zoom level; lw 0: not told
    zxdg_output_v1* xdg=nullptr;
    int turn=0;                              // how the monitor is turned, see turn.hpp
    int raw_w=0,raw_h=0;                     // pixels of the monitor itself
    void upright() {w=turn&1?raw_h:raw_w; h=turn&1?raw_w:raw_h;}
    bool gone=false;                         // unplugged or switched off
  };
  ~wayland_link();
  bool open();
  bool pump();                               // reads what came, without waiting. false: the connection is gone
  void* bind(const wl_interface* i,uint32_t newest);   // nullptr if it is not offered
  uint32_t version(const char* interface) const;       // 0: not offered
  std::vector<screen_info> screens() const;    // all that are on
  const monitor* pick() const;                 // the monitor to show; nullptr if there is none
  const std::vector<std::unique_ptr<monitor>>& monitors() const {return mons_;}
  wl_display* dpy=nullptr;
private:
  struct global {uint32_t name,version;};
  static void on_global(void* self,wl_registry*,uint32_t name,const char* i,uint32_t ver);
  static void on_remove(void* self,wl_registry*,uint32_t name);
  void more(monitor& m);
  wl_registry* reg_=nullptr;
  zxdg_output_manager_v1* xdg_=nullptr;
  std::map<std::string,global> globals_;
  std::vector<std::unique_ptr<monitor>> mons_;
};
