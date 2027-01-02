#include "others.hpp"
#include <algorithm>
#include <cctype>
#include <istream>
bool agent_name(std::string f) {
  std::transform(f.begin(),f.end(),f.begin(),[](unsigned char c){return (char)std::tolower(c);});
  return f.rfind("agent",0)==0;              // agent, agent.exe, agent-2, "agent (deleted)"
}
bool agent_mark(std::istream&f) {
  static const std::string want=std::string("CI-BUILD|")+"agent|";
  std::string part,keep;
  for (size_t all=0;f&&all<(size_t(256)<<20);) {
    part.resize(1<<20);
    f.read(&part[0],(std::streamsize)part.size());
    part.resize((size_t)f.gcount());
    if (part.empty()) break;
    all+=part.size();
    keep+=part;
    if (keep.find(want)!=std::string::npos) return true;
    keep.erase(0,keep.size()>want.size()?keep.size()-want.size():0);   // it may lie across two parts
  }
  return false;
}
