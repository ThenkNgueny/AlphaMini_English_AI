.class public LFrameHandler;
.super Landroid/os/Handler;

.method public constructor <init>(Landroid/os/Looper;)V
    .locals 0
    invoke-direct {p0, p1}, Landroid/os/Handler;-><init>(Landroid/os/Looper;)V
    return-void
.end method

.method public handleMessage(Landroid/os/Message;)V
    .locals 12
    iget v0, p1, Landroid/os/Message;->what:I
    const/16 v1, 0x8
    if-ne v0, v1, :fallback

    invoke-virtual {p1}, Landroid/os/Message;->getData()Landroid/os/Bundle;
    move-result-object v2
    const-string v3, "CAPTURE_DATA"
    invoke-virtual {v2, v3}, Landroid/os/Bundle;->getByteArray(Ljava/lang/String;)[B
    move-result-object v3
    if-eqz v3, :done

    iget v10, p1, Landroid/os/Message;->arg1:I
    iget v11, p1, Landroid/os/Message;->arg2:I
    if-lez v10, :done
    if-lez v11, :done

    :try_start
    new-instance v4, Landroid/graphics/YuvImage;
    move-object v5, v3
    const/16 v6, 0x11
    move v7, v10
    move v8, v11
    const/4 v9, 0x0
    invoke-direct/range {v4 .. v9}, Landroid/graphics/YuvImage;-><init>([BIII[I)V

    new-instance v5, Ljava/io/ByteArrayOutputStream;
    invoke-direct {v5}, Ljava/io/ByteArrayOutputStream;-><init>()V

    new-instance v6, Landroid/graphics/Rect;
    const/4 v7, 0x0
    invoke-direct {v6, v7, v7, v10, v11}, Landroid/graphics/Rect;-><init>(IIII)V
    const/16 v7, 0x50
    invoke-virtual {v4, v6, v7, v5}, Landroid/graphics/YuvImage;->compressToJpeg(Landroid/graphics/Rect;ILjava/io/OutputStream;)Z
    move-result v4
    if-eqz v4, :done

    invoke-virtual {v5}, Ljava/io/ByteArrayOutputStream;->toByteArray()[B
    move-result-object v3

    sget-object v4, LSilentPreviewBridge;->out:Ljava/io/DataOutputStream;
    if-eqz v4, :done
    invoke-virtual {v4, v10}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v4, v11}, Ljava/io/DataOutputStream;->writeInt(I)V
    array-length v5, v3
    invoke-virtual {v4, v5}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v4, v3}, Ljava/io/DataOutputStream;->write([B)V
    invoke-virtual {v4}, Ljava/io/DataOutputStream;->flush()V
    :try_end
    .catch Ljava/lang/Exception; {:try_start .. :try_end} :iofail
    goto :done

:iofail
    move-exception v10
    const-string v3, "SilentPreviewBridge"
    const-string v11, "frame send failed"
    invoke-static {v3, v11, v10}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Throwable;)I
    invoke-static {}, LSilentPreviewBridge;->stopCapture()V
    invoke-static {}, Landroid/os/Looper;->myLooper()Landroid/os/Looper;
    move-result-object v11
    if-eqz v11, :done
    invoke-virtual {v11}, Landroid/os/Looper;->quit()V
    goto :done

:fallback
    invoke-super {p0, p1}, Landroid/os/Handler;->handleMessage(Landroid/os/Message;)V

:done
    return-void
.end method
