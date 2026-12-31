// for tests/kde_fake_test.py: focus_kwin.cpp on its own. "list", "hide <id>", "show <id>" on stdin
#include "../../agent/focus_kwin.hpp"
#include <iostream>
int main() {
  std::cout<<(kwin_here()?"here":"none")<<std::endl;
  std::string l;
  while (std::getline(std::cin,l)) {
    if (l.rfind("hide ",0)==0) kwin_minimize(l.substr(5),true);
    if (l.rfind("show ",0)==0) kwin_minimize(l.substr(5),false);
    std::string o;
    if (l=="list") for (const auto& w:kwin_windows()) o+=w.id+","+std::to_string(w.pid)+","+w.cls+","+w.app+";";
    std::cout<<"= "<<o<<std::endl;
  }
}
