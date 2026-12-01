.class public LVideoRawBridge;
.super Ljava/lang/Object;
.implements Landroid/hardware/Camera$PreviewCallback;

.field private out:Ljava/io/DataOutputStream;
.field private lastSent:J

.method public constructor <init>(Ljava/lang/String;I)V
    .registers 6
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    new-instance v0, Ljava/net/Socket;
    invoke-direct {v0, p1, p2}, Ljava/net/Socket;-><init>(Ljava/lang/String;I)V
    const/4 v1, 0x1
    invoke-virtual {v0, v1}, Ljava/net/Socket;->setTcpNoDelay(Z)V
    new-instance v1, Ljava/io/BufferedOutputStream;
    invoke-virtual {v0}, Ljava/net/Socket;->getOutputStream()Ljava/io/OutputStream;
    move-result-object v2
    const v0, 0x80000
    invoke-direct {v1, v2, v0}, Ljava/io/BufferedOutputStream;-><init>(Ljava/io/OutputStream;I)V
    new-instance v0, Ljava/io/DataOutputStream;
    invoke-direct {v0, v1}, Ljava/io/DataOutputStream;-><init>(Ljava/io/OutputStream;)V
    iput-object v0, p0, LVideoRawBridge;->out:Ljava/io/DataOutputStream;
    const v1, 0x414d5652
    invoke-virtual {v0, v1}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v0}, Ljava/io/DataOutputStream;->flush()V
    const-wide/16 v0, 0x0
    iput-wide v0, p0, LVideoRawBridge;->lastSent:J
    return-void
.end method

.method public onPreviewFrame([BLandroid/hardware/Camera;)V
    .registers 10
    :try_start
    invoke-static {}, Ljava/lang/System;->currentTimeMillis()J
    move-result-wide v0
    iget-wide v2, p0, LVideoRawBridge;->lastSent:J
    sub-long v4, v0, v2
    const-wide/16 v2, 0x64
    cmp-long v6, v4, v2
    if-ltz v6, :done
    iput-wide v0, p0, LVideoRawBridge;->lastSent:J

    invoke-virtual {p2}, Landroid/hardware/Camera;->getParameters()Landroid/hardware/Camera$Parameters;
    move-result-object v0
    invoke-virtual {v0}, Landroid/hardware/Camera$Parameters;->getPreviewSize()Landroid/hardware/Camera$Size;
    move-result-object v0
    iget v1, v0, Landroid/hardware/Camera$Size;->width:I
    iget v2, v0, Landroid/hardware/Camera$Size;->height:I
    array-length v3, p1

    iget-object v4, p0, LVideoRawBridge;->out:Ljava/io/DataOutputStream;
    invoke-virtual {v4, v1}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v4, v2}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v4, v3}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v4, p1}, Ljava/io/DataOutputStream;->write([B)V
    invoke-virtual {v4}, Ljava/io/DataOutputStream;->flush()V
    :done
    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :catch_all
    return-void
    :catch_all
    move-exception v0
    return-void
.end method

.method public static main([Ljava/lang/String;)V
    .registers 12
    :try_start
    sget-object v0, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v1, "VRB:START"
    invoke-virtual {v0, v1}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V

    const/4 v0, 0x0
    aget-object v2, p0, v0
    const/4 v0, 0x1
    aget-object v3, p0, v0
    invoke-static {v3}, Ljava/lang/Integer;->parseInt(Ljava/lang/String;)I
    move-result v3

    new-instance v4, LVideoRawBridge;
    invoke-direct {v4, v2, v3}, LVideoRawBridge;-><init>(Ljava/lang/String;I)V

    sget-object v0, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v1, "VRB:SOCKET"
    invoke-virtual {v0, v1}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V

    const/4 v5, 0x0
    invoke-static {v5}, Landroid/hardware/Camera;->open(I)Landroid/hardware/Camera;
    move-result-object v6

    sget-object v0, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v1, "VRB:OPEN"
    invoke-virtual {v0, v1}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V

    invoke-virtual {v6}, Landroid/hardware/Camera;->getParameters()Landroid/hardware/Camera$Parameters;
    move-result-object v7
    const/16 v0, 0x11
    invoke-virtual {v7, v0}, Landroid/hardware/Camera$Parameters;->setPreviewFormat(I)V
    :size_try_start
    const/16 v0, 0x280
    const/16 v1, 0x1e0
    invoke-virtual {v7, v0, v1}, Landroid/hardware/Camera$Parameters;->setPreviewSize(II)V
    :size_try_end
    .catch Ljava/lang/Throwable; {:size_try_start .. :size_try_end} :size_ignore
    :size_ready
    invoke-virtual {v6, v7}, Landroid/hardware/Camera;->setParameters(Landroid/hardware/Camera$Parameters;)V

    sget-object v0, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v1, "VRB:PARAMS"
    invoke-virtual {v0, v1}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V

    new-instance v8, Landroid/graphics/SurfaceTexture;
    const/16 v0, 0xa
    invoke-direct {v8, v0}, Landroid/graphics/SurfaceTexture;-><init>(I)V
    invoke-virtual {v6, v8}, Landroid/hardware/Camera;->setPreviewTexture(Landroid/graphics/SurfaceTexture;)V

    sget-object v0, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v1, "VRB:SURFACE"
    invoke-virtual {v0, v1}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V

    invoke-virtual {v6, v4}, Landroid/hardware/Camera;->setPreviewCallback(Landroid/hardware/Camera$PreviewCallback;)V
    invoke-virtual {v6}, Landroid/hardware/Camera;->startPreview()V

    sget-object v0, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v1, "VRB:READY"
    invoke-virtual {v0, v1}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V

    :keep_alive
    const-wide/32 v0, 0xea60
    invoke-static {v0, v1}, Ljava/lang/Thread;->sleep(J)V
    goto :keep_alive

    :size_ignore
    move-exception v0
    goto :size_ready

    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :catch_all

    :catch_all
    move-exception v0
    invoke-virtual {v0}, Ljava/lang/Throwable;->printStackTrace()V
    return-void
.end method
