import sys; sys.path.insert(0,sys.argv[1]); from reg import *
ref=load('20261222_013230.JPG',rot180=True)
bare=load('20261222_014012.JPG')
H,n,g=register(bare,ref); print(n,g); print(H)
np.save(sys.argv[1]+'/H_bare.npy',H)
w=cv2.warpPerspective(bare,H,(ref.shape[1],ref.shape[0]))
cv2.imwrite(sys.argv[1]+'/ref.jpg',ref); cv2.imwrite(sys.argv[1]+'/bare_w.jpg',w)
bl=cv2.addWeighted(ref,0.5,w,0.5,0); cv2.imwrite(sys.argv[1]+'/blend.jpg',cv2.resize(bl,(2000,1125)))
