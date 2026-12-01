.class public LSoundDirectionMotion;
.super Ljava/lang/Object;

.field private static lastMoveAt:J

.method public static track(I)I
    .registers 13

    :try_start
    invoke-static {}, Landroid/os/SystemClock;->elapsedRealtime()J
    move-result-wide v0

    sget-wide v2, LSoundDirectionMotion;->lastMoveAt:J
    sub-long v2, v0, v2
    const-wide/16 v4, 0x28a
    cmp-long v6, v2, v4
    if-ltz v6, :skip

    invoke-static {}, Lcom/ubtrobot/motor/MotorApi;->get()Lcom/ubtrobot/motor/MotorApi;
    move-result-object v2

    const/16 v3, 0xd
    const/4 v4, 0x0
    invoke-virtual {v2, v3, v4}, Lcom/ubtrobot/motor/MotorApi;->readAbsoluteAngle(IZ)I
    move-result v5

    const/16 v3, 0xd
    invoke-static {v3}, Lcom/ubtrobot/motor/utils/AngleCheckUtil;->getLowerLimitAngle(I)I
    move-result v6
    invoke-static {v3}, Lcom/ubtrobot/motor/utils/AngleCheckUtil;->getUpperLimitAngle(I)I
    move-result v7

    if-gt v5, v7, :skip
    if-lt v5, v6, :skip

    const/4 v8, 0x0
    if-ltz p0, :mapped

    const/16 v3, 0x87
    if-gt p0, v3, :back
    add-int/lit8 v8, p0, 0x2d
    goto :mapped

    :back
    const/16 v3, 0x168
    if-gt p0, v3, :mapped
    const/16 v3, 0x13b
    sub-int v8, p0, v3

    :mapped
    sub-int v9, v5, v8

    if-le v9, v7, :lower
    move v9, v7
    goto :limit_done

    :lower
    if-ge v9, v6, :limit_done
    move v9, v6

    :limit_done
    sub-int v10, v9, v5

    const/16 v3, 0x50
    if-le v10, v3, :neg80
    const/16 v10, 0x50
    add-int/lit8 v9, v5, 0x50
    goto :delta_done

    :neg80
    const/16 v3, -0x50
    if-ge v10, v3, :delta_done
    const/16 v10, -0x50
    add-int/lit8 v9, v5, -0x50

    :delta_done
    invoke-static {v10}, Ljava/lang/Math;->abs(I)I
    move-result v11

    const/16 v3, 0xa
    if-le v11, v3, :dead_zone

    mul-int/lit8 v4, v11, 0xa
    const/16 v3, 0x12c
    if-ge v4, v3, :runtime_upper
    move v4, v3

    :runtime_upper
    const/16 v3, 0x258
    if-le v4, v3, :move
    move v4, v3

    :move
    sput-wide v0, LSoundDirectionMotion;->lastMoveAt:J
    const/16 v3, 0xd
    const/4 v6, 0x0
    invoke-virtual {v2, v3, v9, v4, v6}, Lcom/ubtrobot/motor/MotorApi;->moveToAbsoluteAngle(IIILcom/ubtrobot/commons/ResponseListener;)V

    sget-object v2, Ljava/lang/System;->out:Ljava/io/PrintStream;
    new-instance v3, Ljava/lang/StringBuilder;
    invoke-direct {v3}, Ljava/lang/StringBuilder;-><init>()V
    const-string v4, "SOUND_TRACK angle="
    invoke-virtual {v3, v4}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    move-result-object v3
    invoke-virtual {v3, p0}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;
    move-result-object v3
    const-string v4, " current="
    invoke-virtual {v3, v4}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    move-result-object v3
    invoke-virtual {v3, v5}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;
    move-result-object v3
    const-string v4, " target="
    invoke-virtual {v3, v4}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    move-result-object v3
    invoke-virtual {v3, v9}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;
    move-result-object v3
    const-string v4, " delta="
    invoke-virtual {v3, v4}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    move-result-object v3
    invoke-virtual {v3, v10}, Ljava/lang/StringBuilder;->append(I)Ljava/lang/StringBuilder;
    move-result-object v3
    invoke-virtual {v3}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;
    move-result-object v3
    invoke-virtual {v2, v3}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V

    return v10

    :dead_zone
    const/4 v0, 0x0
    return v0

    :skip
    const/4 v0, 0x0
    return v0
    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :caught

    :caught
    move-exception v0
    invoke-virtual {v0}, Ljava/lang/Throwable;->printStackTrace()V
    const/4 v0, 0x0
    return v0
.end method
