#include "others.hpp"
#include <winsock2.h>
#include <windows.h>
#include <tlhelp32.h>
#include <filesystem>
#include <fstream>
#include <map>
#include <thread>
namespace {
std::wstring ask_name(DWORD pid) {return L"Local\\computer-inspector-agent-end-"+std::to_wstring(pid);}
std::wstring path_of(HANDLE h) {
  std::wstring p(32768,L'\0');
  DWORD n=(DWORD)p.size();
  if (!QueryFullProcessImageNameW(h,0,&p[0],&n)) n=0;
  p.resize(n);
  return p;
}
}
std::vector<other_agent> other_agents() {
  std::vector<other_agent> v;
  const DWORD me=GetCurrentProcessId();
  DWORD here=0;
  ProcessIdToSessionId(me,&here);            // another student who is signed in keeps theirs
  HANDLE s=CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS,0);
  if (s==INVALID_HANDLE_VALUE) return v;
  std::map<DWORD,std::pair<std::string,DWORD>> found;
  PROCESSENTRY32W e{};
  e.dwSize=sizeof e;
  for (BOOL ok=Process32FirstW(s,&e);ok;ok=Process32NextW(s,&e)) {
    DWORD in=0;
    const std::filesystem::path name(e.szExeFile);
    if (e.th32ProcessID==me||e.th32ParentProcessID==me||!agent_name(name.u8string())||!ProcessIdToSessionId(e.th32ProcessID,&in)||in!=here) continue;
    HANDLE h=OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,FALSE,e.th32ProcessID);
    if (!h) continue;                        // of another account
    const std::filesystem::path p(path_of(h));
    CloseHandle(h);
    std::ifstream f(p,std::ios::binary);
    if (!p.empty()&&f&&agent_mark(f)) found[e.th32ProcessID]={p.u8string(),e.th32ParentProcessID};
  }
  CloseHandle(s);
  for (auto&[pid,x]:found) if (!found.count(x.second)) v.push_back({(uint32_t)pid,x.first});
  return v;
}
std::string end_agent(const other_agent&a) {
  HANDLE h=OpenProcess(PROCESS_TERMINATE|SYNCHRONIZE|PROCESS_QUERY_LIMITED_INFORMATION,FALSE,a.pid);
  if (!h) return GetLastError()==ERROR_INVALID_PARAMETER?"":"it runs as administrator: start this one as administrator, too";   // invalid: gone
  std::string why;
  if (std::filesystem::path(path_of(h)).u8string()==a.path) {          // else another program has the number now
    bool gone=false;
    if (HANDLE ask=OpenEventW(EVENT_MODIFY_STATE,FALSE,ask_name(a.pid).c_str())) {
      SetEvent(ask);
      CloseHandle(ask);
      gone=WaitForSingleObject(h,5000)==WAIT_OBJECT_0;
    }
    if (!gone&&!TerminateProcess(h,1)&&WaitForSingleObject(h,0)!=WAIT_OBJECT_0) why="windows did not allow it";
    else if (!gone&&WaitForSingleObject(h,3000)!=WAIT_OBJECT_0) why="it does not end";
  }
  CloseHandle(h);
  return why;
}
void end_when_asked(std::atomic<bool>&run) {
  HANDLE ask=CreateEventW(nullptr,TRUE,FALSE,ask_name(GetCurrentProcessId()).c_str());
  if (ask) std::thread([ask,&run]{if (WaitForSingleObject(ask,INFINITE)==WAIT_OBJECT_0) run=false;}).detach();
}
