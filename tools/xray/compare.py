import cv2,numpy as np,json,sys
import os
S=os.path.join(os.path.dirname(os.path.abspath(__file__)), '')  # put m3_bare.jpg / m3_back.jpg here
P,O=300,330; ppm=30.0; W,H=int(44.75*ppm),int(14.23*ppm)
T=np.array([[ppm/P,0,-O*ppm/P],[0,ppm/P,-O*ppm/P]],np.float32)
def cu(f):
    im=cv2.imread(S+f); hsv=cv2.cvtColor(im,cv2.COLOR_BGR2HSV)
    v=cv2.GaussianBlur(hsv[...,2].astype(np.float32),(0,0),3); bg=cv2.GaussianBlur(v,(0,0),42)
    m=((v-bg)>0).astype(np.float32)
    silk=((hsv[...,1]<80)&(hsv[...,2]>140)).astype(np.float32)
    gold=((hsv[...,0]<30)&(hsv[...,1]>80)&(hsv[...,2]>120)).astype(np.float32)
    m=np.maximum(m,gold)
    return cv2.warpAffine(m,T,(W,H)),cv2.warpAffine(silk,T,(W,H))
fm,fs=cu('m3_bare.jpg'); bm,bs=cu('m3_back.jpg')
union=np.maximum(fm,bm)>0.5; unk=(fs>0.3)|(bs>0.3)
for k in ('001','002'):
    M=np.array(json.load(open(S+'xray_board_affine.json'))[k])
    A=np.array([[M[0,0],M[1,0],M[2,0]],[M[0,1],M[1,1],M[2,1]],[0,0,1]])
    x=cv2.imread('pics/202612220220940001_20261222%s.png'%k,0).astype(np.float32)
    xr=cv2.warpPerspective(x,A@np.diag([1/ppm,1/ppm,1]),(W,H),flags=cv2.INTER_LINEAR+cv2.WARP_INVERSE_MAP,borderValue=-1)
    cover=cv2.warpPerspective(np.ones_like(x),A@np.diag([1/ppm,1/ppm,1]),(W,H),flags=cv2.INTER_NEAREST+cv2.WARP_INVERSE_MAP)>0
    xb=xr-cv2.GaussianBlur(xr,(0,0),12)
    ok=cover&~unk
    print(k,'xray mean on photo-copper',xb[ok&union].mean(),'on gap',xb[ok&~union].mean())
    np.save(S+'xr_%s.npy'%k,xr); np.save(S+'xcover_%s.npy'%k,cover)
np.save(S+'union.npy',union); np.save(S+'unk.npy',unk)
