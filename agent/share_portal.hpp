#pragma once
#include <cstdint>
#include <memory>
#include <mutex>
#include <string>
#include <vector>
// the screen of a gnome or kde wayland session, through the desktop portal (xdg-desktop-portal)
// and pipewire. the desktop asks the student once; its answer is kept in a file next to the key.
// one session serves the small pictures, the full view and the mouse and keyboard, and it ends
// by itself a minute after the last use. linux only, built with HAVE_PORTAL
struct share_view {                          // one monitor
  std::string id;                            // in screens.hpp; "" if it could not be told
  uint32_t node=0;
  int x=0,y=0,lw=0,lh=0;                     // place and size after the zoom level, when the sharing began
  std::mutex mu;                             // guards the rest
  std::vector<uint8_t> px;                   // bgrx, upright
  int w=0,h=0;
  uint64_t seq=0;                            // 0: no picture yet
};
using share_views=std::vector<std::shared_ptr<share_view>>;

// before anything else. view_only: never ask for the mouse and keyboard
void share_setup(bool view_only,const std::string& token_file);
bool share_offered();                        // this session has such a portal
bool share_can_input();                      // and it takes a mouse and keyboard
// starts it if it is not running and waits up to ms, but not for the student's answer.
// teacher: somebody opened the full view, so it may ask again after a refusal
bool share_begin(bool teacher,int ms,std::string& why);
share_views share_get();                     // empty when it is not running
std::shared_ptr<share_view> share_pick(const share_views& v);   // the monitor of screens.hpp
bool share_grab(std::vector<uint8_t>& rgb,int& w,int& h);       // like grab() in screen.hpp
// the mouse and keyboard. nothing happens unless the student allowed them too
bool share_input_on();
void share_move(uint32_t node,double x,double y);
void share_nudge(double dx,double dy);         // from where it is, in units after the zoom level
void share_button(int code,bool down);
void share_wheel(int dx,int dy);             // 120 = one notch; right and up are positive
void share_key(int code,bool down);
