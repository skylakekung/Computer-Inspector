#include "install.hpp"
#include "common/safe.hpp"
#include "common/exedir.hpp"
#include "common/file_proto.hpp"
#include "common/keys.hpp"
#include <mbedtls/sha256.h>
#include <iostream>
namespace fs=std::filesystem;

struct Installer::sum {
  mbedtls_sha256_context c;
  sum() {mbedtls_sha256_init(&c); mbedtls_sha256_starts(&c,0);}
  ~sum() {mbedtls_sha256_free(&c);}
};
bool sw_name_ok(const std::string&s) {
  if (s.empty()||s.size()>120||!std::isalnum((unsigned char)s[0])) return false;
  for (unsigned char c:s) if (!std::isalnum(c)&&std::string("+._:@/-").find((char)c)==std::string::npos) return false;
  return true;
}
std::string sw_tail(std::string s) {
  std::string o; for (char c:s) if (c=='\n'||(unsigned char)c>=32) o+=c;
  while (!o.empty()&&(o.back()=='\n'||o.back()==' ')) o.pop_back();
  if (o.size()>400) {size_t a=o.size()-400; while (a<o.size()&&((unsigned char)o[a]&0xC0)==0x80) a++; o=o.substr(a);}
  return o;
}
std::string sw_lines::add(const char*b,size_t n) {
  std::string o;
  for (size_t i=0;i<n;i++) {
    const char c=b[i]; const unsigned char u=(unsigned char)c;
    if (esc_==1) {esc_=c=='['?2:c==']'?3:0; continue;}
    if (esc_==2) {if (u>=0x40&&u<=0x7e) esc_=0; continue;}
    if (esc_==3) {if (c=='\a') esc_=0; else if (u==27) esc_=1; continue;}
    if (u==27) {esc_=1; continue;}
    if (c=='\n') {o+=cur_; o+='\n'; cur_.clear(); cr_=false; continue;}
    if (c=='\r') {cr_=true; continue;}
    if (cr_) {cur_.clear(); cr_=false;}
    if (c=='\b') {while (!cur_.empty()&&((unsigned char)cur_.back()&0xC0)==0x80) cur_.pop_back(); if (!cur_.empty()) cur_.pop_back(); continue;}
    if (u<32&&c!='\t') continue;
    cur_+=c;
    if (cur_.size()>=4000&&(u<0x80)) {o+=cur_; o+='\n'; cur_.clear();}
  }
  return o;
}
std::string sw_lines::rest() {std::string o; if (cur_.find_first_not_of(" \t")!=std::string::npos) o=cur_+"\n"; cur_.clear(); cr_=false; esc_=0; return o;}
Installer::Installer(std::function<void(const std::string&,uint64_t)> get,std::function<void(const std::string&,const std::string&,const std::string&)> done,std::function<void(const std::string&,const std::string&,uint64_t,const std::string&)> log)
  :get_(std::move(get)),done_(std::move(done)),log_(std::move(log)),dir_(fs::u8path(exe_dir())/"software") {clean();}
Installer::~Installer() {
  stop_=true;                                // an installer that runs goes on by itself
  if (th_.joinable()) th_.join();
  clean();
}
// beside the helper: students cannot change anything there
void Installer::clean() {std::error_code e; fs::remove_all(dir_,e);}
void Installer::say(const std::string&s) {
  if (s.empty()) return;
  constexpr size_t KEEP=64*1024,ONCE=16*1024;
  std::lock_guard<std::mutex> l(lm_);
  // one that prints without end: only the last of it
  std::string t=s; if (t.size()>ONCE) {const size_t a=t.find('\n',t.size()-ONCE); t="...\n"+(a==std::string::npos?t.substr(t.size()-ONCE):t.substr(a+1));}
  const uint64_t at=from_+text_.size(); text_+=t;
  if (text_.size()>KEEP) {size_t a=text_.find('\n',text_.size()-KEEP); a=a==std::string::npos?text_.size()-KEEP:a+1; from_+=a; text_.erase(0,a);}
  log_(ljob_,lrun_,at,t);
}
void Installer::again(const std::string&job) {
  std::lock_guard<std::mutex> l(lm_);
  if (job==ljob_&&!text_.empty()) log_(ljob_,lrun_,from_,text_);
}
void Installer::end(const std::string&why,const std::string&note) {
  on_=runs_=false; out_.close(); sum_.reset(); clean();
  if (was_.size()>50) was_.clear();
  was_[o_.job]={why,note};
  std::cout<<(o_.op=="remove"?"Removing ":"Installing ")<<(o_.kind=="file"?o_.file:o_.what)<<": "<<(why.empty()?"done":why)<<std::endl;
  done_(o_.job,why,note);
}
void Installer::order(const sw_order&o) {
  std::lock_guard<std::mutex> l(mu_);
  if (auto i=was_.find(o.job);i!=was_.end()) {again(o.job); return done_(o.job,i->second.first,i->second.second);}
  if (on_) {
    if (o.job==o_.job) {if (runs_) again(o.job); else get_(o_.job,at_);}       // the piece may have been lost
    return;                                              // the server asks again
  }
  if (th_.joinable()) th_.join();
  o_=o; on_=true; at_=0;
  {std::lock_guard<std::mutex> g(lm_); ljob_=o.job; lrun_=rand_hex(4); text_.clear(); from_=0;}
  if (o.op!="install"&&o.op!="remove") return end("unknown action","");
  if (o.kind!="file") return go();
  const std::string name=fp::safe_name(o.file);
  if (!o.size||o.size>fp::MAX_FILE||name.empty()) return end("bad file","");
  std::error_code e; clean(); fs::create_directories(dir_,e);
  if (!e) fs::permissions(dir_,fs::perms::owner_all,e);
  const auto sp=fs::space(dir_,e);
  if (e) return end("the folder of the helper cannot be written","");
  if (sp.available<o.size*2+256ull*1024*1024) return end("not enough disk space","");
  path_=dir_/fs::u8path(name);
  out_.open(path_,std::ios::binary|std::ios::trunc);
  if (!out_) return end("the folder of the helper cannot be written","");
  sum_=std::make_unique<sum>();
  get_(o_.job,0);
}
void Installer::piece(const std::string&b) {
  std::lock_guard<std::mutex> l(mu_);
  if (!on_||runs_||b.size()<10||!sum_) return;
  uint64_t at=0; for (int i=1;i<9;i++) at=at<<8|(unsigned char)b[i];
  const size_t n=b.size()-9;
  if (at!=at_||n>o_.size-at_) return;
  mbedtls_sha256_update(&sum_->c,(const unsigned char*)b.data()+9,n);
  if (!out_.write(b.data()+9,(std::streamsize)n)) return end("not enough disk space","");
  at_+=n;
  if (at_<o_.size) return get_(o_.job,at_);
  out_.close();
  unsigned char h[32]; mbedtls_sha256_finish(&sum_->c,h);
  std::string s; for (unsigned char c:h) {s+="0123456789abcdef"[c>>4]; s+="0123456789abcdef"[c&15];}
  if (!out_||s!=o_.sha) return end("the file arrived damaged","");
  go();
}
void Installer::go() {
  runs_=true;
  const sw_order o=o_; const fs::path p=path_;
  th_=std::thread([this,o,p]{
    std::string note,why="failed"; safe("Installing",[&]{why=sw_do(o,p,stop_,note,[this](const std::string&s){say(s);});});
    std::lock_guard<std::mutex> l(mu_);
    if (!stop_) end(why,note);               // stopped: the server asks the next helper again
  });
}
