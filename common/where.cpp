#include "where.hpp"
#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#else
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif
namespace fs=std::filesystem;
static const std::string NAME="computer-inspector-server-";
static fs::path place() {
  if (const char*t=std::getenv("CI_WHERE");t&&*t) return t;      // for the tests
#ifdef _WIN32
  const char*p=std::getenv("PUBLIC");
  return p&&*p?p:"C:\\Users\\Public";
#else
  return "/tmp";
#endif
}
bool server_ok(const server_at&a) {
  if (a.host.empty()||a.host.size()>253||a.port.empty()||a.port.size()>5) return false;
  for (char c:a.host) if (!((c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')||c=='.'||c=='-')) return false;
  for (char c:a.port) if (c<'0'||c>'9') return false;
  const int p=std::atoi(a.port.c_str());
  return a.host[0]!='-'&&a.host[0]!='.'&&p>0&&p<65536;
}
std::string server_line(const server_at&a) {return a.host+":"+a.port+"\n";}
bool server_parse(std::string l,server_at&a) {
  l=l.substr(0,l.find_first_of("\r\n"));
  const size_t c=l.rfind(':');
  if (c==std::string::npos) return false;
  a={l.substr(0,c),l.substr(c+1)};
  return server_ok(a);
}
void server_tell(const server_at&a) {
  if (!server_ok(a)) return;
  const std::string s=server_line(a);
  std::error_code e;
#ifdef _WIN32
  wchar_t u[300]; DWORD n=300; unsigned long long h=1469598103934665603ULL;
  if (!GetUserNameW(u,&n)) return;
  for (const wchar_t*c=u;*c;c++) {h^=(unsigned long long)*c; h*=1099511628211ULL;}
  const fs::path p=place()/(NAME+std::to_string(h)+".txt");
  std::ofstream f(p,std::ios::binary|std::ios::trunc); f<<s;
#else
  // a file of its own, then put in place: whatever another account left under that name is not written through
  const fs::path p=place()/(NAME+std::to_string(getuid())+".txt");
  std::string t=(place()/(NAME+"XXXXXX")).string();
  const int fd=mkstemp(&t[0]);
  if (fd<0) return;
  const bool ok=write(fd,s.data(),s.size())==(ssize_t)s.size()&&fchmod(fd,0644)==0;
  close(fd);
  if (!ok||rename(t.c_str(),p.c_str())!=0) unlink(t.c_str());
#endif
}
std::vector<server_at> server_told() {
  std::vector<std::pair<fs::file_time_type,fs::path>> v;
  std::error_code e;
  size_t seen=0;
  for (fs::directory_iterator i(place(),e),end;!e&&i!=end&&seen<20000;i.increment(e),seen++) {
    const std::string n=i->path().filename().u8string();
    if (n.rfind(NAME,0)!=0||n.size()<4||n.compare(n.size()-4,4,".txt")) continue;
    std::error_code x;
    if (i->symlink_status(x).type()!=fs::file_type::regular||x) continue;
    const auto at=i->last_write_time(x);
    if (!x) v.push_back({at,i->path()});
  }
  std::sort(v.begin(),v.end(),[](auto&a,auto&b){return a.first>b.first;});
  if (v.size()>8) v.resize(8);
  std::vector<server_at> out;
  for (auto&x:v) {
    char b[300]; size_t n=0;
#ifdef _WIN32
    std::ifstream f(x.second,std::ios::binary);
    f.read(b,sizeof b); n=(size_t)f.gcount();
#else
    const int fd=open(x.second.c_str(),O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);      // it may be something else by now
    if (fd<0) continue;
    struct stat st{};
    const ssize_t got=fstat(fd,&st)==0&&S_ISREG(st.st_mode)?read(fd,b,sizeof b):-1;
    close(fd);
    n=got>0?(size_t)got:0;
#endif
    server_at a;
    if (server_parse(std::string(b,n),a)) out.push_back(a);
  }
  return out;
}
