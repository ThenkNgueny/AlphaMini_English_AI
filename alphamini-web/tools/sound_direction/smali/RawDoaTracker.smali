.class public LRawDoaTracker;
.super Ljava/lang/Object;
.implements Lcom/ubtechinc/mini/weinalib/DoaAngleCallback;

.method public constructor <init>()V
    .registers 1
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method

.method public onDoaAngle(S)V
    .registers 3
    invoke-static {p1}, LSoundDirectionMotion;->track(I)I
    move-result v0
    return-void
.end method
