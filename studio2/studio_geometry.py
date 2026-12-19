"""Anchor a selected card to its perimeter so moving contents do not dominate LK."""
import cv2 as cv,numpy as np, math
def find_panel(img,rect,old=None):
    a,b,c,d=rect;w=c-a;h=d-b;H,W=img.shape
    if min(w,h)<26 or w*h<.004*H*W:return
    if old is None:
        inside=img[b:d:2,a:c:2]
        central=np.median(inside)
        if np.mean(abs(inside-central)<23)<.54:return
        levels=[(max(32,int(central)-43),cv.THRESH_BINARY),(min(225,int(central)+43),cv.THRESH_BINARY_INV)]
    else:levels=[old['level']]
    best=None
    for level in levels:
        _,mask=cv.threshold(img,level[0],255,level[1])
        contours=cv.findContours(mask,cv.RETR_LIST,cv.CHAIN_APPROX_SIMPLE)[0]
        for contour in contours:
            x,y,u,v=cv.boundingRect(contour)
            if min(u,v)<20 or u*v<.40*w*h or u*v>2.2*w*h:continue
            if x<=0 or y<=0 or x+u>=W or y+v>=H:continue
            intersect=max(0,min(x+u,c)-max(x,a))*max(0,min(y+v,d)-max(y,b))
            iou=intersect/(u*v+w*h-intersect)
            if iou<(.46 if old else .72):continue
            ar=cv.contourArea(contour)
            (X,Y),(U,V),angle=cv.minAreaRect(contour)
            if min(U,V)<12 or ar/(U*V)<.845:continue
            shape=cv.approxPolyDP(contour,.028*cv.arcLength(contour,True),True)
            if not 4<=len(shape)<=7:continue
            if old and abs(math.log(ar/old['area']))>.45:continue
            if old and abs(((angle-old['angle']+45)%90)-45)>15:continue
            if not best or best['iou']<iou:
                best=dict(iou=iou,area=ar,angle=angle,level=level,center=(X,Y),rect=[x,y,x+u,y+v])
    return best
