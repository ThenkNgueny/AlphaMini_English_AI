.class public final Lcom/alphamini/SauronPreviewBridge$FrameHandler;
.super Landroid/os/Handler;

.method public constructor <init>(Landroid/os/Looper;)V
    .locals 0
    invoke-direct {p0, p1}, Landroid/os/Handler;-><init>(Landroid/os/Looper;)V
    return-void
.end method

.method public handleMessage(Landroid/os/Message;)V
    .locals 16

    iget v0, p1, Landroid/os/Message;->what:I
    const/16 v1, 0x8
    if-ne v0, v1, :done

    invoke-static {}, Ljava/lang/System;->currentTimeMillis()J
    move-result-wide v2
    sget-wide v4, Lcom/alphamini/SauronPreviewBridge;->lastSent:J
    sub-long v6, v2, v4
    const-wide/16 v4, 0x78
    cmp-long v0, v6, v4
    if-ltz v0, :done
    sput-wide v2, Lcom/alphamini/SauronPreviewBridge;->lastSent:J

    :try_start
    invoke-virtual {p1}, Landroid/os/Message;->getData()Landroid/os/Bundle;
    move-result-object v0
    if-eqz v0, :done

    const-string v1, "CAPTURE_DATA"
    invoke-virtual {v0, v1}, Landroid/os/Bundle;->getByteArray(Ljava/lang/String;)[B
    move-result-object v1
    if-eqz v1, :done

    iget v8, p1, Landroid/os/Message;->arg1:I
    iget v9, p1, Landroid/os/Message;->arg2:I
    if-lez v8, :done
    if-lez v9, :done

    new-instance v10, Landroid/graphics/YuvImage;
    move-object v11, v1
    const/16 v12, 0x11
    move v13, v8
    move v14, v9
    const/4 v15, 0x0
    invoke-direct/range {v10 .. v15}, Landroid/graphics/YuvImage;-><init>([BIII[I)V

    new-instance v11, Ljava/io/ByteArrayOutputStream;
    const v0, 0x10000
    invoke-direct {v11, v0}, Ljava/io/ByteArrayOutputStream;-><init>(I)V

    new-instance v12, Landroid/graphics/Rect;
    const/4 v0, 0x0
    invoke-direct {v12, v0, v0, v8, v9}, Landroid/graphics/Rect;-><init>(IIII)V

    const/16 v13, 0x46
    invoke-virtual {v10, v12, v13, v11}, Landroid/graphics/YuvImage;->compressToJpeg(Landroid/graphics/Rect;ILjava/io/OutputStream;)Z
    move-result v0
    if-eqz v0, :done

    invoke-virtual {v11}, Ljava/io/ByteArrayOutputStream;->toByteArray()[B
    move-result-object v1
    array-length v0, v1
    const/16 v2, 0x400
    if-lt v0, v2, :done

    sget-object v2, Lcom/alphamini/SauronPreviewBridge;->out:Ljava/io/DataOutputStream;
    if-eqz v2, :done
    invoke-virtual {v2, v8}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v2, v9}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v2, v0}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v2, v1}, Ljava/io/DataOutputStream;->write([B)V
    invoke-virtual {v2}, Ljava/io/DataOutputStream;->flush()V
    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :catch_all
    goto :done

    :catch_all
    move-exception v0
    invoke-virtual {v0}, Ljava/lang/Throwable;->printStackTrace()V
    invoke-static {}, Lcom/alphamini/SauronPreviewBridge;->shutdown()V

    :done
    return-void
.end method
