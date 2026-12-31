#pragma once
#include <cstddef>
#include <cstdint>
// a picture as the monitor gets it, turned upright. how: as wl_output counts it (0 normal, 1 to 3
// a quarter turn more each, counter-clockwise; +4: mirrored first). w and h are the upright size
inline bool turn_swaps(int how) {return (how&1)!=0;}
// where the upright pixel 0,y is in the raw picture, and the step to the next one, in pixels
struct turn_line {int x,y,dx,dy;};
inline turn_line turn_at(int how,int w,int h,int y) {
  switch (how&7) {
    case 1: return {y,w-1,0,-1};
    case 2: return {w-1,h-1-y,-1,0};
    case 3: return {h-1-y,0,0,1};
    case 4: return {w-1,y,-1,0};
    case 5: return {y,0,0,1};
    case 6: return {0,h-1-y,1,0};
    case 7: return {h-1-y,w-1,0,-1};
  }
  return {0,y,1,0};
}
