import cv2,numpy as np,re,json
import os; S=os.path.join(os.path.dirname(os.path.abspath(__file__)), '')
s=open('tools/gen_kicad.py').read(); b=s[s.index("VIAS = ["):s.index("NETS = {}")]
V=np.array([tuple(map(float,m)) for m in re.findall(r"\(([\d.]+), ([\d.]+)\)",b)]); V=np.delete(V,4,0)
res={}
for k in ('001','002'):
    im=cv2.imread('pics/202612220220940001_20261222%s.png'%k,0)
    g=cv2.GaussianBlur(im,(0,0),1.2)
    c=cv2.HoughCircles(g,cv2.HOUGH_GRADIENT,1,8,param1=60,param2=14,minRadius=5,maxRadius=11)[0]
    pts=c[:,:2]; H,W=im.shape
    D=np.zeros((H*2,W*2),np.float32)
    for x,y in pts: cv2.circle(D,(int(x),int(y)),3,1,-1)
    D=cv2.GaussianBlur(D,(0,0),2)
    best=None
    for sc in np.arange(27.0,31.0,0.1):
        # orient 6: board (x,y) -> img (sx*y? ) use swap=1 (orient&4), sx=-1, sy=1 : B=(y,x)*(-1,1) -> img = sc*(-y, x)+t
        Bv=np.stack([-V[:,1],V[:,0]],1)*sc
        Bv-=Bv.min(0)
        bw,bh=int(Bv[:,0].max())+10,int(Bv[:,1].max())+10
        T=np.zeros((bh,bw),np.float32)
        for x,y in Bv: cv2.circle(T,(int(x)+5,int(y)+5),3,1,-1)
        T=cv2.GaussianBlur(T,(0,0),2)
        Dp=np.zeros((H+2*bh,W+2*bw),np.float32); Dp[bh:bh+H,bw:bw+W]=D[:H,:W]
        r=cv2.matchTemplate(Dp,T,cv2.TM_CCORR)
        _,mv,_,ml=cv2.minMaxLoc(r)
        if best is None or mv>best[0]: best=(mv,sc,ml,Bv,bw,bh)
    mv,sc,ml,Bv,bw,bh=best
    proj=Bv+np.array([ml[0]-bw+5,ml[1]-bh+5])
    d=np.linalg.norm(proj[:,None]-pts[None],axis=2); j=d.argmin(1); ok=d.min(1)<5
    A=np.hstack([V[ok],np.ones((ok.sum(),1))]); M,_,_,_=np.linalg.lstsq(A,pts[j[ok]],rcond=None)
    err=np.linalg.norm(A@M-pts[j[ok]],axis=1)
    print(k,'sc',round(sc,2),'matches',ok.sum(),'rms',round(float(np.sqrt((err**2).mean())),2))
    res[k]=M.tolist()
json.dump(res,open(S+'xray_board_affine.json','w'))
# ICP refine: vias + SE balls + U2 thermal vias, against all detected circles
res=json.load(open(S+'xray_board_affine.json'))
for k in ('001','002'):
    im=cv2.imread('pics/202612220220940001_20261222%s.png'%k,0)
    g=cv2.GaussianBlur(im,(0,0),1.2)
    c=cv2.HoughCircles(g,cv2.HOUGH_GRADIENT,1,6,param1=60,param2=12,minRadius=4,maxRadius=12)[0]
    pts=c[:,:2]; M=np.array(res[k])
    for thr in (6,4,3,2.5,2.5):
        A=np.hstack([V,np.ones((len(V),1))]); proj=A@M
        d=np.linalg.norm(proj[:,None]-pts[None],axis=2); j=d.argmin(1); ok=d.min(1)<thr
        M,_,_,_=np.linalg.lstsq(A[ok],pts[j[ok]],rcond=None)
        err=np.linalg.norm(A[ok]@M-pts[j[ok]],axis=1)
        print(k,thr,ok.sum(),round(float(np.sqrt((err**2).mean())),2))
    res[k]=M.tolist()
json.dump(res,open(S+'xray_board_affine.json','w'))
