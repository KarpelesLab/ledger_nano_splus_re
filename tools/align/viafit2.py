import cv2, numpy as np, sys, json
S=sys.argv[1]
f=cv2.imread(S+'/mosaic_bare.jpg')
hsv=cv2.cvtColor(f,cv2.COLOR_BGR2HSV)
g=hsv[...,2].astype(np.float32)
dog=cv2.GaussianBlur(g,(0,0),14)-cv2.GaussianBlur(g,(0,0),5)
green=((hsv[...,0]>35)&(hsv[...,0]<90)&(hsv[...,1]>80)).astype(np.uint8)
green=cv2.erode(green,np.ones((31,31),np.uint8))
dog[green==0]=0
# local maxima
mx=cv2.dilate(dog,np.ones((41,41)))
pk=np.argwhere((dog==mx)&(dog>10))
F=np.array([((x-220)/200,(y-220)/200) for y,x in pk])
print(len(F),'front dark dots')
V=np.array([(x,y) for x,y,r in json.load(open(S+'/back_mm.json'))['vias']])
best=None
for dx in np.arange(-0.8,0.81,0.04):
  for dy in np.arange(-0.8,0.81,0.04):
    d=np.linalg.norm((V+[dx,dy])[:,None,:]-F[None],axis=2).min(1)
    s=(d<0.06).sum()
    if best is None or s>best[0]: best=(s,dx,dy)
print('best shift',best)
A=np.array([[1,0,best[1]],[0,1,best[2]]],float)
for it in range(6):
    P=np.c_[V,np.ones(len(V))]@A.T
    D=np.linalg.norm(P[:,None,:]-F[None],axis=2); j=D.argmin(1); d=D.min(1)
    ok=d<(0.12 if it<2 else 0.06)
    A,_=cv2.estimateAffine2D(V[ok].astype(np.float32),F[j[ok]].astype(np.float32),method=cv2.LMEDS)
    res=np.linalg.norm(np.c_[V[ok],np.ones(ok.sum())]@A.T-F[j[ok]],axis=1)
    print(it,ok.sum(),'rms',np.sqrt((res**2).mean()).round(4))
print(A)
json.dump({'A':A.tolist()},open(S+'/back_fix_mm.json','w'))
