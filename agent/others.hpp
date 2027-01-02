#pragma once
#include <atomic>
#include <cstdint>
#include <string>
#include <vector>
// other agents of this account on this computer, for --force (others_posix.cpp, others_win.cpp).
// told apart from other programs called "agent" by the build mark in the file (common/build_mark.hpp)
struct other_agent {uint32_t pid=0; std::string path;};
std::vector<other_agent> other_agents();     // without this one, and without the windows they opened themselves
// asks it to end, so that a lock or focus mode is undone; after 5 s it is ended. "" when it is gone, else why not
std::string end_agent(const other_agent&a);
void end_when_asked(std::atomic<bool>&run);  // windows: lets the above ask. others have SIGTERM
// shared: does this name belong to an agent, and is the mark in that file
bool agent_name(std::string file);
bool agent_mark(std::istream&f);
