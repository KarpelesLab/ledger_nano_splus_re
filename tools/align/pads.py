import cv2, numpy as np, sys, json
S=sys.argv[1]
im=cv2.imread(S+'/mosaic_bare.jpg')
hsv=cv2.cvtColor(im,cv2.COLOR_BGR2HSV)
m=((hsv[...,1]<90)&(hsv[...,2]>120)).astype(np.uint8)
m=cv2.morphologyEx(m,cv2.MORPH_CLOSE,np.ones((7,7),np.uint8))
m=cv2.morphologyEx(m,cv2.MORPH_OPEN,np.ones((5,5),np.uint8))
n,lab,st,cen=cv2.connectedComponentsWithStats(m)
pads=[]
for i in range(1,n):
    x,y,w,h,a=st[i]
    if a<250 or a>400000: continue
    if a/(w*h)<0.55: continue   # silkscreen text is sparse-ish
    pads.append(dict(id=len(pads),cx=(cen[i][0]-220)/200,cy=(cen[i][1]-220)/200,w=w/200,h=h/200,fill=a/(w*h)))
json.dump(pads,open(S+'/pads.json','w'),indent=0)
o=im.copy()
for p in pads:
    cx,cy=p['cx']*200+220,p['cy']*200+220
    cv2.rectangle(o,(int(cx-p['w']*100),int(cy-p['h']*100)),(int(cx+p['w']*100),int(cy+p['h']*100)),(255,0,255),2)
    cv2.putText(o,str(p['id']),(int(cx-15),int(cy+8)),0,0.8,(0,0,255),2)
cv2.imwrite(S+'/pads_ol.jpg',o)
H,W=o.shape[:2]
# tiles 1800x1100
k=0
for y0 in range(0,H,1050):
    for x0 in range(0,W,1700):
        t=o[y0:y0+1150,x0:x0+1800]
        cv2.imwrite(S+'/pt_%d_%d.jpg'%(y0//1050,x0//1700),t); k+=1
print(len(pads),k,W,H)
