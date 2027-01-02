#pragma once
#include <string>
#include <vector>
// where the server is, told on this computer: the agent writes down the address with which it signed in, and the
// helper tries it when its own does not work (README "Helper"). every account can write there, so it is only a hint:
// the pin decides whether it is the server
struct server_at {std::string host,port;};
bool server_ok(const server_at&a);           // looks like an address
std::string server_line(const server_at&a);
bool server_parse(std::string line,server_at&a);
void server_tell(const server_at&a);         // this account's
std::vector<server_at> server_told();        // every account's, the newest first, at most 8
