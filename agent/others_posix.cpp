#include "others.hpp"
#include <algorithm>
#include <cerrno>
#include <csignal>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <map>
#include <unistd.h>
#ifdef __APPLE__
#include <libproc.h>
#include <sys/proc_info.h>
#include <sys/sysctl.h>
#else
#include <dirent.h>
#include <sys/stat.h>
#endif
namespace {
#ifdef __APPLE__
// how it was started: the program, then its arguments. also there when the file was replaced or deleted
std::vector<std::string> started(pid_t pid) {
  int m[3]={CTL_KERN,KERN_PROCARGS2,pid};
  size_t n=0;
  if (sysctl(m,3,nullptr,&n,nullptr,0)!=0||n<sizeof(int)) return {};
  std::string b(n,'\0');
  if (sysctl(m,3,&b[0],&n,nullptr,0)!=0||n<sizeof(int)) return {};
  b.resize(n);
  int argc=0;
  std::memcpy(&argc,b.data(),sizeof argc);
  std::vector<std::string> v;
  size_t i=sizeof argc;
  for (int k=0;k<=argc&&i<b.size();k++) {
    const size_t e=std::min(b.find('\0',i),b.size());
    v.push_back(b.substr(i,e-i));
    i=e+1;
    if (!k) while (i<b.size()&&!b[i]) i++;   // filled up after the program's path
  }
  return v;
}
#endif
// path and parent of a program of this account; false: not one of them, or it ended
bool look(pid_t pid,std::string&path,pid_t&parent) {
#ifdef __APPLE__
  proc_bsdshortinfo b{};
  if (proc_pidinfo(pid,PROC_PIDT_SHORTBSDINFO,0,&b,sizeof b)!=(int)sizeof b||b.pbsi_uid!=getuid()||b.pbsi_status==5) return false;   // 5: a zombie
  char p[PROC_PIDPATHINFO_MAXSIZE];
  const int n=proc_pidpath(pid,p,sizeof p);
  path.assign(p,n>0?(size_t)n:0);
  if (path.empty()) {const auto a=started(pid); if (!a.empty()) path=a[0];}      // the file is not there any more
  if (path.empty()) return false;
  parent=(pid_t)b.pbsi_ppid;
  return true;
#else
  const std::string d="/proc/"+std::to_string(pid);
  struct stat s{};
  if (stat(d.c_str(),&s)!=0||s.st_uid!=getuid()) return false;
  char p[4096];
  const ssize_t n=readlink((d+"/exe").c_str(),p,sizeof p);
  if (n<=0) return false;                    // also a zombie
  path.assign(p,(size_t)n);
  std::ifstream f(d+"/stat");
  std::string l;
  std::getline(f,l);
  const size_t c=l.rfind(')');               // the name before it may have spaces
  if (c==std::string::npos||c+4>l.size()) return false;
  parent=(pid_t)std::atoi(l.c_str()+c+4);
  return true;
#endif
}
std::vector<pid_t> all() {
  std::vector<pid_t> v;
#ifdef __APPLE__
  const int n=proc_listpids(PROC_ALL_PIDS,0,nullptr,0);
  if (n<=0) return v;
  v.resize((size_t)n/sizeof(pid_t)+64);
  const int got=proc_listpids(PROC_ALL_PIDS,0,v.data(),(int)(v.size()*sizeof(pid_t)));
  v.resize(got>0?(size_t)got/sizeof(pid_t):0);
#else
  if (DIR* d=opendir("/proc")) {
    while (dirent* e=readdir(d)) if (e->d_name[0]>='1'&&e->d_name[0]<='9') v.push_back((pid_t)std::atoi(e->d_name));
    closedir(d);
  }
#endif
  return v;
}
bool is_agent(pid_t pid,const std::string&path) {
  if (!agent_name(path.substr(path.rfind('/')+1))) return false;
#ifdef __APPLE__
  std::ifstream f(path,std::ios::binary);
  if (!f) {                                  // deleted: what only our agent is started with
    const auto a=started(pid);
    return std::any_of(a.begin(),a.end(),[](const std::string&x){return x=="--pin"||x=="--pin-file";});
  }
#else
  std::ifstream f("/proc/"+std::to_string(pid)+"/exe",std::ios::binary);   // works when the file was replaced, too
#endif
  (void)pid;
  return f&&agent_mark(f);
}
}
std::vector<other_agent> other_agents() {
  std::map<pid_t,std::pair<std::string,pid_t>> found;
  for (pid_t p:all()) {
    std::string path; pid_t up=0;
    if (p>1&&p!=getpid()&&look(p,path,up)&&up!=getpid()&&is_agent(p,path)) found[p]={path,up};
  }
  std::vector<other_agent> v;
  for (auto&[p,x]:found) if (!found.count(x.second)&&p!=getppid()) v.push_back({(uint32_t)p,x.first});   // its windows end with it
  return v;
}
std::string end_agent(const other_agent&a) {
  const pid_t pid=(pid_t)a.pid;
  auto gone=[&]{std::string p; pid_t up=0; return !look(pid,p,up)||p.substr(p.rfind('/')+1,5)!=a.path.substr(a.path.rfind('/')+1,5);};   // or another program has the number now
  for (int sig:{SIGTERM,SIGKILL}) {
    if (gone()) return "";
    if (kill(pid,sig)!=0) return errno==ESRCH?"":std::strerror(errno);
    for (int i=0;i<(sig==SIGTERM?50:20);i++) {usleep(100000); if (gone()) return "";}
  }
  return "it does not end";
}
void end_when_asked(std::atomic<bool>&) {}
