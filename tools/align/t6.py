import cv2, numpy as np, sys, json
S=sys.argv[1]
k=2.688
src=np.float32([(210,290),(893,572),(1307,548),(1635,310),(1840,310),(1635,755),(1840,760)])*k
dst=np.float32([(417,238),(2077,929),(3095,827),(3869,286),(4369,298),(3869,1352),(4369,1357)])
A,inl=cv2.estimateAffinePartial2D(src,dst)
r=np.linalg.norm(np.c_[src,np.ones(7)]@A.T-dst,axis=1); print(A, r.round(1), 'scale',np.hypot(*A[0,:2]))
b=cv2.imread(S+'/back_m.jpg'); f=cv2.imread(S+'/canon_bare.jpg')
ob=cv2.warpAffine(b,A,(f.shape[1],f.shape[0])); cv2.imwrite(S+'/canon_back.jpg',ob)
np.save(S+'/A_backm2canon.npy',A)
bl=cv2.addWeighted(f,0.5,ob,0.5,0); cv2.imwrite(S+'/blend_fb.jpg',cv2.resize(bl,None,fx=0.42,fy=0.42))
