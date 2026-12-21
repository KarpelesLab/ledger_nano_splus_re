import cv2,json,sys
S=sys.argv[1]; D=json.load(open(S+'/ov.json'))
for side,img in (('F','docs/img/stitched_front_bare.jpg'),('B','docs/img/stitched_back.jpg')):
    im=cv2.imread(img)
    P=lambda x,y:(int(x*200+220),int(y*200+220))
    for kind,r,ref in D['items'][side]:
        cv2.rectangle(im,P(r[0],r[1]),P(r[2],r[3]),(0,0,255) if kind=='pad' else (255,255,0),3)
    for e in D['edges']:
        for a,b in zip(e[:-1],e[1:]): cv2.line(im,P(*a),P(*b),(255,0,255),3)
    cv2.imwrite(S+'/ovk_%s.jpg'%side,im)
    for i,x0 in enumerate((0,3100,6200)):
        cv2.imwrite(S+'/ovk_%s%d.jpg'%(side,i),im[:,x0:x0+3200])
