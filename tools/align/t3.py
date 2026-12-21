import cv2, numpy as np, sys, json
S=sys.argv[1]
ref=cv2.imread(S+'/ref.jpg'); bare=cv2.imread(S+'/bare_w.jpg')
c=np.load(S+'/outline_ref.npy').reshape(-1,2)
PX=109.4
(cx,cy),(w,h),ang=cv2.minAreaRect(c.astype(np.float32))
th=np.deg2rad(ang)
R=np.array([[np.cos(-th),-np.sin(-th)],[np.sin(-th),np.cos(-th)]])
q=(c-[cx,cy])@R.T
x0,y0=q.min(0); x1,y1=q.max(0); print('bbox mm',(x1-x0)/PX,(y1-y0)/PX)
# affine ref px -> mm
A=np.zeros((3,3)); A[:2,:2]=R/PX; A[:2,2]=(-R@[cx,cy]-[x0,y0])/PX; A[2,2]=1
np.save(S+'/A_ref2mm.npy',A)
mmc=(np.c_[c,np.ones(len(c))]@A.T)[:,:2]
json.dump(mmc.tolist(),open(S+'/outline_mm.json','w'))
RES=100; M=1.0
BW=(x1-x0)/PX; BH=(y1-y0)/PX
W,Hh=int((BW+2*M)*RES),int((BH+2*M)*RES)
T=np.array([[RES,0,M*RES],[0,RES,M*RES],[0,0,1]])@A
for name,img in [('canon_front',ref),('canon_bare',bare)]:
    o=cv2.warpPerspective(img,T,(W,Hh)); cv2.imwrite(S+'/'+name+'.jpg',o)
np.save(S+'/T_ref2canon.npy',T)
o=cv2.imread(S+'/canon_bare.jpg')
pts=((mmc+M)*RES).astype(np.int32)
cv2.polylines(o,[pts],True,(0,0,255),2)
for x in range(0,int(BW)+1):
    cv2.line(o,(int((x+M)*RES),0),(int((x+M)*RES),15),(255,255,0),2)
cv2.imwrite(S+'/canon_bare_ol.jpg',cv2.resize(o,None,fx=0.4,fy=0.4))
print(W,Hh)
