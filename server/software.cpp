#include "software.hpp"
#include "common/file_proto.hpp"
#include "common/keys.hpp"
#include "common/updater.hpp"
#include <algorithm>
#include <chrono>
#include <fstream>
namespace fs=std::filesystem;
using json=nlohmann::json;

static json put(const software::item&i) {
  return {{"id",i.id},{"name",i.name},{"kind",i.kind},{"win",i.win},{"lin",i.lin},{"args",i.args},{"match",i.match},{"file",i.file},{"os",i.os},{"sha",i.sha},{"size",i.size}};
}
static software::item take(const json&j) {
  software::item i; auto s=[&](const char*k){return j.at(k).get<std::string>();};
  i.id=s("id"); i.name=s("name"); i.kind=s("kind"); i.win=s("win"); i.lin=s("lin"); i.args=s("args"); i.match=s("match"); i.file=s("file"); i.os=s("os"); i.sha=s("sha"); i.size=j.at("size");
  return i;
}
static json put(const software::job&j) {
  json o={{"id",j.id},{"op",j.op},{"to",j.to},{"by",j.by},{"item",put(j.it)},{"at",j.at},{"made",j.made},{"pcs",json::object()}};
  for (auto&[id,p]:j.pcs) o["pcs"][id]={{"st",p.st},{"why",p.why},{"note",p.note},{"at",p.at}};
  return o;
}
std::string software::os_of(const std::string&f) {
  std::string l=f; for (char&c:l) if (c>='A'&&c<='Z') c=(char)(c+32);
  auto ends=[&](const std::string&e){return l.size()>e.size()&&l.compare(l.size()-e.size(),e.size(),e)==0;};
  return ends(".msi")||ends(".exe")?"windows":ends(".deb")||ends(".rpm")||ends(".pkg.tar.zst")||ends(".pkg.tar.xz")||ends(".pkg.tar.gz")?"linux":ends(".pkg")?"macos":"";
}
void software::open(const fs::path&dir) {
  std::lock_guard<std::mutex> l(mu_);
  dir_=dir; std::error_code e; fs::create_directories(dir_/"software",e);
  fs::remove(dir_/"software"/"upload",e);
  fs::create_directories(dir_/"software-logs",e); fs::permissions(dir_/"software-logs",fs::perms::owner_all,e);
  std::ifstream f(dir_/"software.json",std::ios::binary);
  const json j=f?json::parse(f,nullptr,false):json();
  if (!j.is_object()) return;
  if (j.contains("items")&&j["items"].is_array()) for (auto&x:j["items"]) try {v_.push_back(take(x));} catch (const json::exception&) {}
  if (j.contains("jobs")&&j["jobs"].is_array()) for (auto&x:j["jobs"]) try {
    job a{x.at("id"),x.at("op"),x.at("to"),x.at("by"),take(x.at("item")),x.at("at"),x.at("made"),{}};
    for (auto&[id,p]:x.at("pcs").items()) a.pcs[id]={p.at("st"),p.at("why"),p.at("note"),p.at("at"),""};
    jobs_.push_back(std::move(a));
  } catch (const json::exception&) {}
}
void software::save() {
  rev_++;
  json j={{"items",json::array()},{"jobs",json::array()}};
  for (auto&x:v_) j["items"].push_back(put(x));
  for (auto&x:jobs_) j["jobs"].push_back(put(x));
  const fs::path to=dir_/"software.json"; fs::path tmp=to; tmp+=".tmp";
  {
    std::ofstream f(tmp,std::ios::binary|std::ios::trunc);
    f<<j.dump(-1,' ',false,json::error_handler_t::replace);
    if (!f.flush()) return;
  }
  std::error_code e; fs::permissions(tmp,fs::perms::owner_read|fs::perms::owner_write,e); fs::rename(tmp,to,e);
}
fs::path software::log_path(const std::string&job,const std::string&pc) const {
  std::string h; for (unsigned char c:pc) {h+="0123456789abcdef"[c>>4]; h+="0123456789abcdef"[c&15];}
  return dir_/"software-logs"/job/h;         // no id can lead out of the folder
}
void software::note(const std::string&job,const std::string&pc,json x,int64_t now) const {
  const fs::path p=log_path(job,pc); std::error_code e; fs::create_directories(p.parent_path(),e);
  x["t"]=now;
  {std::ofstream f(p,std::ios::binary|std::ios::app); f<<x.dump(-1,' ',false,json::error_handler_t::replace)<<'\n';}
  if (fs::file_size(p,e)<=LOG_MAX||e) return;
  std::ifstream in(p,std::ios::binary); std::string s((std::istreambuf_iterator<char>(in)),{}); in.close();
  const size_t a=s.find('\n',s.size()-LOG_MAX/2);
  std::ofstream f(p,std::ios::binary|std::ios::trunc); f<<json{{"t",now},{"k","cut"}}.dump()<<'\n'<<(a==std::string::npos?"":s.substr(a+1));
}
void software::said(const std::string&pc,const std::string&id,const std::string&run,uint64_t at,const std::string&text,int64_t now) {
  if (run.empty()||run.size()>16||text.empty()||text.size()>80*1024) return;
  std::lock_guard<std::mutex> l(mu_);
  for (auto&j:jobs_) if (j.id==id) {
    const auto p=j.pcs.find(pc); if (p==j.pcs.end()||p->second.st!=1) return;
    auto&h=heard_[id+"/"+pc];
    if (h.first.empty()) {                   // the server is new: the file knows
      std::ifstream f(log_path(id,pc),std::ios::binary); std::string s;
      while (std::getline(f,s)) {const json x=json::parse(s,nullptr,false); if (x.is_object()&&x.contains("r")&&x["r"].is_string()&&x.contains("n")&&x["n"].is_number_unsigned()) h={x["r"],x["n"]};}
    }
    if (h.first!=run) h={run,0};
    if (at+text.size()<=h.second) return;    // sent again after a new connection
    const std::string s=at<h.second?text.substr((size_t)(h.second-at)):text;
    h.second=at+text.size(); note(id,pc,{{"s",s},{"r",run},{"n",h.second}},now);
    return;
  }
}
bool software::log(const std::string&id,const std::string&pc,json&o) const {
  std::lock_guard<std::mutex> l(mu_);
  for (auto&j:jobs_) if (j.id==id) {
    const auto p=j.pcs.find(pc); if (p==j.pcs.end()) return false;
    o={{"ok",true},{"st",p->second.st},{"why",p->second.why},{"note",p->second.note},{"at",j.at},{"made",j.made},{"by",j.by},{"log",json::array()}};
    std::ifstream f(log_path(id,pc),std::ios::binary); std::string s;
    while (std::getline(f,s)) {json x=json::parse(s,nullptr,false); if (!x.is_object()) continue; x.erase("r"); x.erase("n"); o["log"].push_back(std::move(x));}
    return true;
  }
  return false;
}
void software::tidy_logs() {
  std::error_code e;
  for (auto&d:fs::directory_iterator(dir_/"software-logs",e)) {
    const std::string n=d.path().filename().string(); size_t i=0;
    for (;i<jobs_.size()&&jobs_[i].id!=n;i++) {}
    const bool busy=i<jobs_.size()&&std::any_of(jobs_[i].pcs.begin(),jobs_[i].pcs.end(),[](auto&p){return p.second.st<2;});
    if (i<jobs_.size()&&(busy||i+LOGS>=jobs_.size())) continue;
    std::error_code x; fs::remove_all(d.path(),x);
  }
  for (auto h=heard_.begin();h!=heard_.end();) {
    const std::string id=h->first.substr(0,h->first.find('/')),pc=h->first.substr(id.size()+1);
    const bool on=std::any_of(jobs_.begin(),jobs_.end(),[&](const job&j){const auto p=j.pcs.find(pc); return j.id==id&&p!=j.pcs.end()&&p->second.st==1;});
    h=on?std::next(h):heard_.erase(h);
  }
}
// files that no program and no open order needs any more
void software::tidy() {
  std::error_code e;
  for (auto&d:fs::directory_iterator(dir_/"software",e)) {
    const std::string n=d.path().filename().string();
    if (n=="upload"||std::any_of(v_.begin(),v_.end(),[&](const item&i){return i.sha==n;})) continue;
    if (std::any_of(jobs_.begin(),jobs_.end(),[&](const job&j){return j.it.sha==n&&std::any_of(j.pcs.begin(),j.pcs.end(),[](auto&p){return p.second.st<2;});})) continue;
    fs::remove(d.path(),e);
  }
}
json software::say() const {
  std::lock_guard<std::mutex> l(mu_);
  json j={{"items",json::array()},{"jobs",json::array()},{"rev",rev_}};
  for (auto&x:v_) j["items"].push_back(put(x));
  for (auto i=jobs_.rbegin();i!=jobs_.rend();++i) j["jobs"].push_back(put(*i));
  return j;
}
uint64_t software::rev() const {std::lock_guard<std::mutex> l(mu_); return rev_;}
bool software::find(const std::string&id,item&o) const {std::lock_guard<std::mutex> l(mu_); for (auto&x:v_) if (x.id==id) {o=x; return true;} return false;}
std::string software::begin(const std::string&by,const std::string&name,uint64_t size,std::string&f) {
  std::lock_guard<std::mutex> l(mu_);
  const std::string n=fp::safe_name(name);
  if (os_of(n).empty()) return "bad file";
  if (!size||size>fp::MAX_FILE) return "size";
  std::error_code e; const auto sp=fs::space(dir_/"software",e);
  if (e||sp.available<size+512ull*1024*1024||!std::ofstream(dir_/"software"/"upload",std::ios::binary|std::ios::trunc)) return "disk";
  f=up_=rand_hex(8); by_=by; name_=n; size_=size; have_=0;
  return "";
}
std::string software::data(const std::string&by,const std::string&f,uint64_t at,const std::string&d,uint64_t&have,bool&ready) {
  std::lock_guard<std::mutex> l(mu_);
  ready=false; have=have_;
  if (f.empty()||f!=up_||by!=by_) return "unknown";
  if (at!=have_) return "at";
  if (d.empty()||d.size()>size_-have_) return "size";
  std::ofstream o(dir_/"software"/"upload",std::ios::binary|std::ios::app);
  if (!o.write(d.data(),(std::streamsize)d.size())||!o.flush()) {up_.clear(); return "disk";}
  have=have_+=d.size(); ready=have_==size_;
  return "";
}
std::string software::set(item&i,const std::string&f) {
  std::lock_guard<std::mutex> l(mu_);
  auto old=std::find_if(v_.begin(),v_.end(),[&](const item&x){return x.id==i.id;});
  if (!i.id.empty()&&old==v_.end()) return "unknown";
  if (i.kind=="file") {
    if (!f.empty()) {
      if (f!=up_||have_!=size_) return "no file";
      const fs::path p=dir_/"software"/"upload"; std::error_code e;
      i.file=name_; i.os=os_of(name_); i.size=size_; i.sha=Updater::sha_of(p); up_.clear();
      if (i.sha.empty()) return "disk";
      fs::rename(p,path(i.sha),e); if (e) return "disk";
    } else if (old!=v_.end()&&old->kind=="file") {i.file=old->file; i.os=old->os; i.size=old->size; i.sha=old->sha;}
    else return "no file";
    i.win.clear(); i.lin.clear();
  } else {i.file.clear(); i.os.clear(); i.sha.clear(); i.size=0; i.args.clear();}
  if (i.id.empty()) {
    if (v_.size()>=200) return "too many";
    int n=0; for (auto&x:v_) n=std::max(n,std::atoi(x.id.c_str()+1));
    i.id="p"+std::to_string(n+1); v_.push_back(i);
  } else *old=i;
  tidy(); save(); return "";
}
bool software::drop(const std::string&id,std::string&name) {
  std::lock_guard<std::mutex> l(mu_);
  auto i=std::find_if(v_.begin(),v_.end(),[&](const item&x){return x.id==id;});
  if (i==v_.end()) return false;
  name=i->name; v_.erase(i); tidy(); save(); return true;
}
std::string software::add(job&j) {
  std::lock_guard<std::mutex> l(mu_);
  auto open=[](const job&x){return std::any_of(x.pcs.begin(),x.pcs.end(),[](auto&p){return p.second.st<2;});};
  if (std::count_if(jobs_.begin(),jobs_.end(),open)>=100) return "too many";
  for (size_t i=0;jobs_.size()>=150&&i<jobs_.size();) {if (open(jobs_[i])) i++; else jobs_.erase(jobs_.begin()+(long)i);}
  j.id=rand_hex(8); jobs_.push_back(j); tidy_logs(); save(); return "";
}
bool software::cancel(const std::string&id,job&o,int64_t now) {
  std::lock_guard<std::mutex> l(mu_);
  for (auto&j:jobs_) if (j.id==id) {
    bool any=false; for (auto&[k,p]:j.pcs) if (!p.st) {p.st=4; any=true; note(id,k,{{"k","cancel"}},now);}
    if (any) {tidy(); save();}
    o=j; return any;
  }
  return false;
}
std::vector<software::order> software::tick(int64_t now,const std::map<std::string,std::pair<std::string,std::string>>&here,std::vector<end>&ended) {
  std::lock_guard<std::mutex> l(mu_);
  std::vector<order> out; bool ch=false; int busy=0; std::map<std::string,bool> on;
  auto msg=[&](const job&j,const std::string&id,pc&p,const std::string&c){
    const item&i=j.it; const std::string&os=here.at(id).first;
    note(j.id,id,{{"k",p.conn.empty()&&p.at==now?"sent":"again"}},now); p.conn=c;
    out.push_back({id,{{"type","sw"},{"job",j.id},{"op",j.op},{"kind",i.kind},{"what",i.kind=="name"?i.name:os=="windows"?i.win:i.lin},{"file",i.file},{"size",i.size},{"sha",i.sha},{"args",i.args}}});
  };
  auto fail=[&](job&j,const std::string&id,pc&p,const std::string&why){p.st=3; p.why=why; p.at=now; ch=true; note(j.id,id,{{"k","bad"},{"w",why}},now); ended.push_back({j,id,why,""});};
  for (auto&j:jobs_) for (auto&[id,p]:j.pcs) if (p.st==1) {
    if (now-p.at>LONGEST) {fail(j,id,p,"no answer"); continue;}
    busy++; on[id]=true;
    // a new connection: it may not have heard, or not have been able to answer
    if (auto h=here.find(id);h!=here.end()&&p.conn!=h->second.second) msg(j,id,p,h->second.second);
  }
  for (auto&j:jobs_) if (j.at<=now) for (auto&[id,p]:j.pcs) if (p.st==0) {
    const auto h=here.find(id);
    if (h==here.end()) {if (now-j.at>WAIT) fail(j,id,p,"offline"); continue;}
    if (on.count(id)||busy>=AT_ONCE) continue;           // one after the other
    const std::string&os=h->second.first; const item&i=j.it;
    if (i.kind=="file"?os!=i.os:i.kind=="pkg"&&(os=="windows"?i.win:os=="linux"?i.lin:std::string()).empty()) {fail(j,id,p,"other system"); continue;}
    p.st=1; p.at=now; busy++; on[id]=true; ch=true; msg(j,id,p,h->second.second);
  }
  if (ch) {tidy(); save();}
  return out;
}
std::string software::piece(const std::string&pc,const std::string&id,uint64_t at,int64_t now) {
  std::lock_guard<std::mutex> l(mu_);
  for (auto&j:jobs_) if (j.id==id) {
    const auto p=j.pcs.find(pc);
    if (p==j.pcs.end()||p->second.st!=1||at>=j.it.size) return "";
    std::string s(1,'I'); for (int i=7;i>=0;i--) s+=(char)(at>>(8*i)&0xff);
    std::string d((size_t)std::min<uint64_t>(fp::PIECE,j.it.size-at),'\0');
    std::ifstream f(path(j.it.sha),std::ios::binary);
    if (!f.seekg((std::streamoff)at)||!f.read(&d[0],(std::streamsize)d.size())) return "";
    if (!at) note(id,pc,{{"k","file"},{"w",j.it.file},{"z",j.it.size}},now);
    if (at+d.size()>=j.it.size) note(id,pc,{{"k","whole"}},now);
    return s+d;
  }
  return "";
}
bool software::ended(const std::string&id,const std::string&job_,const std::string&why,const std::string&note,int64_t now,end&e) {
  std::lock_guard<std::mutex> l(mu_);
  for (auto&j:jobs_) if (j.id==job_) {
    auto p=j.pcs.find(id); if (p==j.pcs.end()||p->second.st!=1) return false;
    p->second={why.empty()?2:3,why,note,now,""}; e={j,id,why,note};
    this->note(job_,id,why.empty()?json{{"k","ok"},{"w",note}}:json{{"k","bad"},{"w",why}},now);
    tidy(); save(); return true;
  }
  return false;
}
