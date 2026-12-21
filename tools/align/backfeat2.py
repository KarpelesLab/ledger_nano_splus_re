import cv2, numpy as np, sys, json
S=sys.argv[1]
b=cv2.imread(S+'/mosaic_back.jpg')
hsv=cv2.cvtColor(b,cv2.COLOR_BGR2HSV)
gold=((hsv[...,0]>10)&(hsv[...,0]<34)&(hsv[...,1]>80)&(hsv[...,2]>110)).astype(np.uint8)
gold=cv2.morphologyEx(gold,cv2.MORPH_CLOSE,np.ones((5,5),np.uint8))
cs,_=cv2.findContours(gold,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
vias=[];tps=[];sq=[]
for c in cs:
    a=cv2.contourArea(c); (x,y),r=cv2.minEnclosingCircle(c); bx,by,bw,bh=cv2.boundingRect(c)
    X,Y,R=(x-220)/200,(y-220)/200,r/200
    if R<0.18: continue
    circ=a/(np.pi*r*r); rect=a/(bw*bh)
    if circ>0.6 and R<0.36: vias.append((round(X,3),round(Y,3),round(R,3)))
    elif circ>0.6 and R<0.75: tps.append((round(X,3),round(Y,3),round(R,3)))
    elif rect>0.7 and R<0.6: sq.append((round(X,3),round(Y,3),round(bw/200,2),round(bh/200,2)))
sil=((hsv[...,1]<70)&(hsv[...,2]>130)).astype(np.uint8)
sil=cv2.morphologyEx(sil,cv2.MORPH_OPEN,np.ones((5,5),np.uint8))
n,lab,st,cen=cv2.connectedComponentsWithStats(sil)
silv=[]
for i in range(1,n):
    x,y,w,h,a=st[i]
    if 150<a<60000 and a/(w*h)>0.6 and w<300 and h<300:
        silv.append((round((cen[i][0]-220)/200,3),round((cen[i][1]-220)/200,3),round(w/200,2),round(h/200,2)))
print(len(vias),len(tps),len(sq),len(silv))
print('TPS',sorted(tps)); print('SQ',sq); print('SILV',sorted(silv))
json.dump({'vias':vias,'tps':tps,'sq':sq,'silv':silv},open(S+'/back_mm.json','w'))
