import cv2, numpy as np, sys
def load(p, rot180=False, flip=False):
    im=cv2.imread(p)
    if rot180: im=cv2.rotate(im,cv2.ROTATE_180)
    if flip: im=cv2.flip(im,1)
    return im
def register(src, dst, scale=0.5, ratio=0.75, model='homography'):
    s1=cv2.resize(src,None,fx=scale,fy=scale); s2=cv2.resize(dst,None,fx=scale,fy=scale)
    sift=cv2.SIFT_create(nfeatures=20000)
    k1,d1=sift.detectAndCompute(cv2.cvtColor(s1,cv2.COLOR_BGR2GRAY),None)
    k2,d2=sift.detectAndCompute(cv2.cvtColor(s2,cv2.COLOR_BGR2GRAY),None)
    m=cv2.BFMatcher().knnMatch(d1,d2,k=2)
    good=[a for a,b in m if a.distance<ratio*b.distance]
    p1=np.float32([k1[a.queryIdx].pt for a in good])/scale
    p2=np.float32([k2[a.trainIdx].pt for a in good])/scale
    if model=='homography':
        H,inl=cv2.findHomography(p1,p2,cv2.RANSAC,4.0)
    else:
        A,inl=cv2.estimateAffinePartial2D(p1,p2,method=cv2.RANSAC,ransacReprojThreshold=4.0); H=np.vstack([A,[0,0,1]])
    return H, int(inl.sum()), len(good)
