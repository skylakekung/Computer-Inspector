#pragma once
#include <string>
#include <vector>
// the windows of kde on wayland, for focus mode. only a script inside kwin may see and minimize
// them: it is loaded while focus mode is on, and asks the agent over the session's d-bus
struct kwin_window {std::string id,cls,app; int pid=0;};
bool kwin_here();                            // this session is one, and takes scripts
std::vector<kwin_window> kwin_windows();     // those not minimized
void kwin_minimize(const std::string& id,bool away);
