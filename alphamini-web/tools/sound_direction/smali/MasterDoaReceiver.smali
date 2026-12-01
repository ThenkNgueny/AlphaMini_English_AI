.class public LMasterDoaReceiver;
.super Lcom/ubtrobot/speech/receivers/WakeupAngleReceiver;

.method public constructor <init>()V
    .registers 1
    invoke-direct {p0}, Lcom/ubtrobot/speech/receivers/WakeupAngleReceiver;-><init>()V
    return-void
.end method

.method protected onWakeup(Lcom/ubtrobot/speech/parcelable/MicrophoneWakeupAngle;)V
    .registers 3
    invoke-virtual {p1}, Lcom/ubtrobot/speech/parcelable/MicrophoneWakeupAngle;->angle()I
    move-result v0
    invoke-static {v0}, LSoundDirectionMotion;->track(I)I
    move-result v1
    return-void
.end method