.class public LSoundDirectionReceiver;
.super Lcom/ubtrobot/speech/receivers/WakeupAngelReceiver;

.method public constructor <init>()V
    .registers 1
    invoke-direct {p0}, Lcom/ubtrobot/speech/receivers/WakeupAngelReceiver;-><init>()V
    return-void
.end method

.method public onWakeupAngel(Lcom/ubtrobot/speech/protos/Speech$WakeupParam;)V
    .registers 2
    invoke-virtual {p1}, Lcom/ubtrobot/speech/protos/Speech$WakeupParam;->getAngle()I
    move-result v0
    invoke-static {v0}, LSoundDirectionMotion;->track(I)I
    return-void
.end method
