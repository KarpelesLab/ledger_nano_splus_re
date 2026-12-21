import cv2, numpy as np, sys, json, glob
S=sys.argv[1]; which=sys.argv[2]
RES=200; M=1.0; W,H=int(46.7*RES)+2*int(M*RES)//2*0+int(48.7*RES)-int(46.7*RES)+int(46.7*RES)-int(46.7*RES), 0
# canonical(100px/mm, origin margin 1mm) -> mosaic(200px/mm, same margin)
W,H=int(46.86*RES),int(16.36*RES)
C2M=np.diag([2.0,2.0,1.0])
base={'front':S+'/canon_front.jpg','bare':S+'/canon_bare.jpg','back':S+'/canon_back.jpg'}[which]
lists={'front':sorted(glob.glob('20261112_1743*.JPG')+glob.glob('20261112_17440*.JPG')+glob.glob('20261112_17441*.JPG')+glob.glob('20261112_17442*.JPG')+glob.glob('20261112_17444*.JPG'))+['20261222_013128.JPG','20261222_013134.JPG','20261222_013141.JPG','20261222_013147.JPG','20261222_013152.JPG'],
 'bare':['20261222_0141%02d.JPG'%i for i in (22,28,32,37,41,46,50)],
 'back':['20261222_0141%02d.JPG'%i for i in (59,)]+['20261222_0142%02d.JPG'%i for i in (4,10,14,20,26,33)]}[which]
b=cv2.imread(base); bg=cv2.cvtColor(b,cv2.COLOR_BGR2GRAY)
sift=cv2.SIFT_create(nfeatures=40000)
kb,db=sift.detectAndCompute(bg,None)
acc=np.zeros((H,W,3),np.float32); wsum=np.zeros((H,W),np.float32)
# base as low weight fill
bw=cv2.warpPerspective(b,C2M,(W,H)).astype(np.float32); acc+=bw*0.01; wsum+=0.01
res={}
for f in lists:
    im=cv2.imread(f)
    if im is None: continue
    for flipmode in ([None] if which!='back' else [1,0,-1,None]):
        imf=im if flipmode is None else cv2.flip(im,flipmode)
        s=0.5
        sm=cv2.resize(imf,None,fx=s,fy=s)
        k,d=sift.detectAndCompute(cv2.cvtColor(sm,cv2.COLOR_BGR2GRAY),None)
        mt=cv2.BFMatcher().knnMatch(d,db,k=2)
        good=[a for a,c in mt if a.distance<0.75*c.distance]
        if len(good)<20: continue
        p1=np.float32([k[a.queryIdx].pt for a in good])/s; p2=np.float32([kb[a.trainIdx].pt for a in good])
        Hm,inl=cv2.findHomography(p1,p2,cv2.RANSAC,3.0)
        if Hm is not None and inl.sum()>=40: break
    else:
        print(f,'FAIL'); continue
    print(f,flipmode,len(good),int(inl.sum()))
    Ht=C2M@Hm
    w=cv2.warpPerspective(imf,Ht,(W,H),flags=cv2.INTER_AREA).astype(np.float32)
    msk=cv2.warpPerspective(np.ones(imf.shape[:2],np.float32),Ht,(W,H))
    msk=cv2.erode(msk,np.ones((15,15)))
    # feather + sharpness weight
    dist=cv2.distanceTransform((msk>0.5).astype(np.uint8),cv2.DIST_L2,5); wt=np.minimum(dist/150,1)**2
    acc+=w*wt[...,None]; wsum+=wt
    res[f]=(flipmode,Ht.tolist())
out=(acc/np.maximum(wsum,1e-6)[...,None]).clip(0,255).astype(np.uint8)
cv2.imwrite(S+'/mosaic_%s.jpg'%which,out,[cv2.IMWRITE_JPEG_QUALITY,92])
json.dump(res,open(S+'/mosaic_%s.json'%which,'w'))
cv2.imwrite(S+'/mosaic_%s_s.jpg'%which,cv2.resize(out,None,fx=0.2,fy=0.2))
