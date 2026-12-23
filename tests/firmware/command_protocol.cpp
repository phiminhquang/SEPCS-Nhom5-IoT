#include "../../firmware/shared/CommandProtocol.h"
#include <assert.h>
#include <stdio.h>
int main(){
 SepcsCommandProtocol p;strcpy(p.boot,"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa");
 const char* id="11111111-1111-4111-8111-111111111111";
 assert(p.check(id,p.boot,1)==SepcsCommandProtocol::NEW_COMMAND);
 p.remember(id,1);assert(p.check(id,p.boot,1)==SepcsCommandProtocol::DUPLICATE);
 assert(p.check(id,"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",1)==SepcsCommandProtocol::BOOT_MISMATCH);
 assert(p.check(id,p.boot,2)==SepcsCommandProtocol::INVALID_COMMAND);
 for(int i=2;i<30;i++){char s[37];snprintf(s,sizeof(s),"%08x-1111-4111-8111-111111111111",i);p.remember(s,i);}
 assert(p.check(id,p.boot,1)==SepcsCommandProtocol::STALE_COMMAND);
 SepcsCommandProtocol reboot;strcpy(reboot.boot,"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb");
 assert(reboot.check(id,p.boot,100)==SepcsCommandProtocol::BOOT_MISMATCH);
 assert(reboot.check(id,reboot.boot,100)==SepcsCommandProtocol::NEW_COMMAND);
 assert(p.check("<bad>",p.boot,1)==SepcsCommandProtocol::INVALID_COMMAND);
}
