/* jeq eq.txt : live EQ between the pasco patch and the sound card (JACK).
 * eq.txt, one filter a line:  hp FREQ Q | peak FREQ GAIN_DB Q | gain DB
 *   dyn FREQ Q DB   holds the band around FREQ under DB (rms): only cuts when it is louder
 *   mono            both outputs get 0.707 (L + R): the sculpture has one speaker
 * Read again whenever it changes. On exit the patch is wired straight back; if
 * RNBO reloads the patch and wires it straight, it is put through here again. */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>
#include <math.h>
#include <signal.h>
#include <sys/stat.h>
typedef struct C C; typedef struct P P;
C *jack_client_open(const char*,int,int*,...);
P *jack_port_register(C*,const char*,const char*,unsigned long,unsigned long);
void *jack_port_get_buffer(P*,uint32_t);
int jack_set_process_callback(C*,int(*)(uint32_t,void*),void*);
int jack_set_xrun_callback(C*,int(*)(void*),void*);
void jack_on_shutdown(C*,void(*)(void*),void*);
int jack_activate(C*); int jack_connect(C*,const char*,const char*); int jack_disconnect(C*,const char*,const char*);
int jack_client_close(C*);
P *jack_port_by_name(C*,const char*); int jack_port_connected_to(P*,const char*);
#define MAXF 12
#define MAXD 8
typedef struct { int n, mono; double gain; double c[MAXF][5]; int dyn; struct { double b[5], lim; } d[MAXD]; } Set;
static Set sets[2]; static volatile int cur; static int used;
static double st[2][2][MAXF][2];           /* [set][channel][filter][2] */
static double dz[2][2][MAXD][2], de[2][2][MAXD]; /* [set][channel][dyn]: band-pass state, mean square */
static P *in[2], *out[2]; static volatile int quit, gone, xr;
static const char *SRC[2]={"pasco_v2-0:out1","pasco_v2-0:out2"}, *DST[2]={"system:playback_1","system:playback_2"};
static const char *IN[2]={"pasco-eq:in1","pasco-eq:in2"}, *OUT[2]={"pasco-eq:out1","pasco-eq:out2"};
static double run(int s,int c,double x,double other){
  if(sets[s].mono) x=M_SQRT1_2*(x+other);
  for(int f=0;f<sets[s].n;f++){ double *k=sets[s].c[f], *z=st[s][c][f], y=k[0]*x+z[0];
    z[0]=k[1]*x-k[3]*y+z[1]; z[1]=k[2]*x-k[4]*y; x=y; }
  x*=sets[s].gain;
  for(int i=0;i<sets[s].dyn;i++){ double *k=sets[s].d[i].b, *z=dz[s][c][i], *e=&de[s][c][i];
    double y=k[0]*x+z[0], T=sets[s].d[i].lim;
    z[0]=k[1]*x-k[3]*y+z[1]; z[1]=k[2]*x-k[4]*y;
    *e+=(y*y>*e?1/(.008*48000):1/(.12*48000))*(y*y-*e);
    double v=sqrt(*e); if(v>T) x-=(1-T/v)*y; }
  return x; }
static int proc(uint32_t n,void*a){
  int to=cur, from=used;                    /* crossfade over one block on a change */
  if(to!=from) { memset(st[to],0,sizeof st[to]); memset(dz[to],0,sizeof dz[to]); memcpy(de[to],de[from],sizeof de[to]); }
  float *w[2]={jack_port_get_buffer(in[0],n),jack_port_get_buffer(in[1],n)};
  for(int c=0;c<2;c++){ float *i=w[c],*q=w[1-c],*o=jack_port_get_buffer(out[c],n);
    for(uint32_t k=0;k<n;k++){ double v=run(to,c,i[k],q[k]);
      if(to!=from){ double m=(double)k/n; v=m*v+(1-m)*run(from,c,i[k],q[k]); }
      o[k]=v+1e-20; } }
  used=to; return 0; }
static int xrun(void*a){xr++;return 0;}
static void stop(int s){quit=1;} static void down(void*a){gone=quit=1;}
/* patch -> here -> sound card, and nothing around it. 0 if the patch is not there. */
static int wire(C*j){
  for(int i=0;i<2;i++){ P*s=jack_port_by_name(j,SRC[i]); if(!s||!jack_port_by_name(j,DST[i])) return 0;
    if(!jack_port_connected_to(out[i],DST[i])&&jack_connect(j,OUT[i],DST[i])) return 0;
    if(!jack_port_connected_to(s,IN[i])&&jack_connect(j,SRC[i],IN[i])) return 0;
    if(jack_port_connected_to(s,DST[i])) jack_disconnect(j,SRC[i],DST[i]); }
  return 1; }
static int load(const char*path,Set*s){
  FILE*f=fopen(path,"r"); if(!f)return 0; char l[200]; Set t; memset(&t,0,sizeof t); t.gain=1; double D;
  while(fgets(l,sizeof l,f)){ double F,G=0,Q; double *k=t.c[t.n];
    if(!strncmp(l,"mono",4)){ t.mono=1; continue; }
    if(sscanf(l,"gain %lf",&G)==1){ if(G>12)G=12; t.gain=pow(10,G/20); continue; }
    if(sscanf(l,"dyn %lf %lf %lf",&F,&Q,&D)==3){ if(t.dyn>=MAXD||F<10||F>20000||Q<.1||Q>30) continue;
      double w=2*M_PI*F/48000,al=sin(w)/(2*Q),a=1+al; double *b=t.d[t.dyn].b; t.d[t.dyn++].lim=pow(10,D/20);
      b[0]=al/a; b[1]=0; b[2]=-al/a; b[3]=-2*cos(w)/a; b[4]=(1-al)/a; continue; }
    int hp=sscanf(l,"hp %lf %lf",&F,&Q)==2; if(!hp&&sscanf(l,"peak %lf %lf %lf",&F,&G,&Q)!=3) continue;
    if(t.n>=MAXF||F<10||F>20000||Q<.1||Q>30||fabs(G)>24) continue;
    double w=2*M_PI*F/48000,cw=cos(w),al=sin(w)/(2*Q),A=pow(10,G/40),a0;
    if(hp){ a0=1+al; k[0]=(1+cw)/2/a0; k[1]=-(1+cw)/a0; k[2]=k[0]; k[3]=-2*cw/a0; k[4]=(1-al)/a0; }
    else { a0=1+al/A; k[0]=(1+al*A)/a0; k[1]=-2*cw/a0; k[2]=(1-al*A)/a0; k[3]=-2*cw/a0; k[4]=(1-al/A)/a0; }
    t.n++; }
  fclose(f); *s=t; return 1; }
int main(int c,char**v){
  if(c<2||!load(v[1],&sets[0])){puts("no eq file");return 1;}
  if(c==4){ /* test: jeq eq.txt in.f32 out.f32, mono 48 kHz floats */
    FILE*i=fopen(v[2],"rb"),*o=fopen(v[3],"wb"); float x; if(!i||!o)return 1;
    sets[0].mono=0; while(fread(&x,4,1,i)==1){ x=run(0,0,x,0); fwrite(&x,4,1,o); } fclose(o); return 0; }
  struct stat b; stat(v[1],&b); time_t mt=b.st_mtime;
  C*j=jack_client_open("pasco-eq",1,0); if(!j){puts("no jack");return 1;}
  in[0]=jack_port_register(j,"in1","32 bit float mono audio",1,0); in[1]=jack_port_register(j,"in2","32 bit float mono audio",1,0);
  out[0]=jack_port_register(j,"out1","32 bit float mono audio",2,0); out[1]=jack_port_register(j,"out2","32 bit float mono audio",2,0);
  jack_set_process_callback(j,proc,0); jack_set_xrun_callback(j,xrun,0); jack_on_shutdown(j,down,0);
  signal(SIGTERM,stop); signal(SIGINT,stop);
  if(jack_activate(j))return 1;
  printf("eq ready: %d filters, %d limited bands%s\n",sets[0].n,sets[0].dyn,sets[0].mono?", mono":""); fflush(stdout); int said=0, on=-1;
  while(!quit){ int w=wire(j); if(w!=on&&!quit){ on=w; puts(w?"wired in":"waiting for the patch"); fflush(stdout); }
    usleep(200000);
    if(!stat(v[1],&b)&&b.st_mtime!=mt&&cur==used){ mt=b.st_mtime; int o=1-cur; if(load(v[1],&sets[o])){cur=o; printf("eq changed: %d filters, %d limited bands\n",sets[o].n,sets[o].dyn); fflush(stdout);} }
    if(xr!=said){said=xr; printf("xruns %d\n",said); fflush(stdout);} }
  if(gone) return 1;                        /* RNBO stopped: systemd starts us again */
  for(int i=0;i<2;i++) jack_connect(j,SRC[i],DST[i]);
  jack_client_close(j); return 0; }
