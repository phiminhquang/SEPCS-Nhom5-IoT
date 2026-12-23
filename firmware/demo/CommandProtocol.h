#pragma once
#include <stdint.h>
#include <stddef.h>
#include <string.h>
// No heap, clock or platform dependency
// old QoS duplicates from executing again even after the small ACK cache wraps.
class SepcsCommandProtocol {
public:
 enum Decision { NEW_COMMAND, DUPLICATE, BOOT_MISMATCH, STALE_COMMAND, INVALID_COMMAND };
 char boot[33] = {};
 uint64_t highest = 0;
 static bool validId(const char* id) {
  if(!id||strlen(id)!=36)return false;
  for(size_t i=0;i<36;i++){if(i==8||i==13||i==18||i==23){if(id[i]!='-')return false;}
   else if(!((id[i]>='0'&&id[i]<='9')||(id[i]>='a'&&id[i]<='f')||(id[i]>='A'&&id[i]<='F')))return false;}
  return true;
 }
 Decision check(const char* id,const char* target,uint64_t seq) const {
  if(!validId(id)||!seq||seq>9007199254740991ULL)return INVALID_COMMAND;
  if(!target||strcmp(target,boot))return BOOT_MISMATCH;
  for(size_t i=0;i<16;i++)if(!strcmp(ids[i],id))return sequences[i]==seq?DUPLICATE:INVALID_COMMAND;
  return seq<=highest?STALE_COMMAND:NEW_COMMAND;
 }
 void remember(const char* id,uint64_t seq){strncpy(ids[next],id,36);ids[next][36]=0;sequences[next]=seq;next=(next+1)%16;if(seq>highest)highest=seq;}
private:
 char ids[16][37] = {};uint64_t sequences[16] = {};size_t next=0;
};
