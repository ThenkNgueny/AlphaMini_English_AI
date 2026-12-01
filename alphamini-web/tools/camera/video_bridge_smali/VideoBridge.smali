.class public LVideoBridge;
.super Ljava/lang/Object;
.implements Landroid/hardware/Camera$PreviewCallback;

.field private out:Ljava/io/DataOutputStream;
.field private socket:Ljava/net/Socket;
.field private lastSent:J

.method public constructor <init>(Ljava/lang/String;I)V
    .registers 6
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V

    new-instance v0, Ljava/net/Socket;
    invoke-direct {v0, p1, p2}, Ljava/net/Socket;-><init>(Ljava/lang/String;I)V
    iput-object v0, p0, LVideoBridge;->socket:Ljava/net/Socket;

    const/4 v1, 0x1
    invoke-virtual {v0, v1}, Ljava/net/Socket;->setTcpNoDelay(Z)V

    new-instance v1, Ljava/io/BufferedOutputStream;
    invoke-virtual {v0}, Ljava/net/Socket;->getOutputStream()Ljava/io/OutputStream;
    move-result-object v2
    const v0, 0x20000
    invoke-direct {v1, v2, v0}, Ljava/io/BufferedOutputStream;-><init>(Ljava/io/OutputStream;I)V

    new-instance v0, Ljava/io/DataOutputStream;
    invoke-direct {v0, v1}, Ljava/io/DataOutputStream;-><init>(Ljava/io/OutputStream;)V
    iput-object v0, p0, LVideoBridge;->out:Ljava/io/DataOutputStream;

    const v1, 0x414d5650
    invoke-virtual {v0, v1}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v0}, Ljava/io/DataOutputStream;->flush()V

    const-wide/16 v0, 0x0
    iput-wide v0, p0, LVideoBridge;->lastSent:J
    return-void
.end method

.method public onPreviewFrame([BLandroid/hardware/Camera;)V
    .registers 14

    :try_start
    invoke-static {}, Ljava/lang/System;->currentTimeMillis()J
    move-result-wide v0
    iget-wide v2, p0, LVideoBridge;->lastSent:J
    sub-long v4, v0, v2
    const-wide/16 v2, 0x64
    cmp-long v6, v4, v2
    if-ltz v6, :done
    iput-wide v0, p0, LVideoBridge;->lastSent:J

    invoke-virtual {p2}, Landroid/hardware/Camera;->getParameters()Landroid/hardware/Camera$Parameters;
    move-result-object v0
    invoke-virtual {v0}, Landroid/hardware/Camera$Parameters;->getPreviewSize()Landroid/hardware/Camera$Size;
    move-result-object v0
    iget v1, v0, Landroid/hardware/Camera$Size;->width:I
    iget v2, v0, Landroid/hardware/Camera$Size;->height:I

    new-instance v3, Landroid/graphics/YuvImage;
    move-object v4, p1
    const/16 v5, 0x11
    move v6, v1
    move v7, v2
    const/4 v8, 0x0
    invoke-direct/range {v3 .. v8}, Landroid/graphics/YuvImage;-><init>([BIII[I)V

    new-instance v4, Ljava/io/ByteArrayOutputStream;
    const v5, 0x10000
    invoke-direct {v4, v5}, Ljava/io/ByteArrayOutputStream;-><init>(I)V

    new-instance v5, Landroid/graphics/Rect;
    const/4 v6, 0x0
    invoke-direct {v5, v6, v6, v1, v2}, Landroid/graphics/Rect;-><init>(IIII)V

    const/16 v6, 0x3c
    invoke-virtual {v3, v5, v6, v4}, Landroid/graphics/YuvImage;->compressToJpeg(Landroid/graphics/Rect;ILjava/io/OutputStream;)Z
    move-result v3
    if-eqz v3, :done

    invoke-virtual {v4}, Ljava/io/ByteArrayOutputStream;->toByteArray()[B
    move-result-object v3
    array-length v4, v3

    iget-object v5, p0, LVideoBridge;->out:Ljava/io/DataOutputStream;
    invoke-virtual {v5, v1}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v5, v2}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v5, v4}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v5, v3}, Ljava/io/DataOutputStream;->write([B)V
    invoke-virtual {v5}, Ljava/io/DataOutputStream;->flush()V

    :done
    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :catch_all
    return-void

    :catch_all
    move-exception v0
    return-void
.end method

.method public static main([Ljava/lang/String;)V
    .registers 14

    :try_start
    array-length v0, p0
    const/4 v1, 0x2
    if-lt v0, v1, :bad_args

    const/4 v0, 0x0
    aget-object v2, p0, v0

    const/4 v0, 0x1
    aget-object v3, p0, v0
    invoke-static {v3}, Ljava/lang/Integer;->parseInt(Ljava/lang/String;)I
    move-result v3

    const/4 v4, 0x0
    array-length v0, p0
    const/4 v1, 0x3
    if-lt v0, v1, :camera_id_ready
    const/4 v0, 0x2
    aget-object v0, p0, v0
    invoke-static {v0}, Ljava/lang/Integer;->parseInt(Ljava/lang/String;)I
    move-result v4

    :camera_id_ready
    invoke-static {}, Landroid/os/Looper;->prepare()V

    # app_process has no application package by default. Attach a plain
    # Application to the real PcCodeMao package context so legacy Camera.open()
    # reports com.ubt.pccodemao to CameraService instead of null/android.
    invoke-static {}, Landroid/app/ActivityThread;->systemMain()Landroid/app/ActivityThread;
    move-result-object v9
    invoke-virtual {v9}, Landroid/app/ActivityThread;->getSystemContext()Landroid/app/ContextImpl;
    move-result-object v10
    const-string v11, "com.ubt.pccodemao"
    const/4 v12, 0x0
    invoke-virtual {v10, v11, v12}, Landroid/content/Context;->createPackageContext(Ljava/lang/String;I)Landroid/content/Context;
    move-result-object v10
    const-class v11, Landroid/app/Application;
    invoke-static {v11, v10}, Landroid/app/Instrumentation;->newApplication(Ljava/lang/Class;Landroid/content/Context;)Landroid/app/Application;
    move-result-object v11
    const-class v10, Landroid/app/ActivityThread;
    const-string v12, "mInitialApplication"
    invoke-virtual {v10, v12}, Ljava/lang/Class;->getDeclaredField(Ljava/lang/String;)Ljava/lang/reflect/Field;
    move-result-object v10
    const/4 v12, 0x1
    invoke-virtual {v10, v12}, Ljava/lang/reflect/AccessibleObject;->setAccessible(Z)V
    invoke-virtual {v10, v9, v11}, Ljava/lang/reflect/Field;->set(Ljava/lang/Object;Ljava/lang/Object;)V

    new-instance v5, LVideoBridge;
    invoke-direct {v5, v2, v3}, LVideoBridge;-><init>(Ljava/lang/String;I)V

    invoke-static {v4}, Landroid/hardware/Camera;->open(I)Landroid/hardware/Camera;
    move-result-object v6
    if-eqz v6, :camera_failed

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

    new-instance v8, Landroid/graphics/SurfaceTexture;
    const/16 v0, 0xa
    invoke-direct {v8, v0}, Landroid/graphics/SurfaceTexture;-><init>(I)V
    invoke-virtual {v6, v8}, Landroid/hardware/Camera;->setPreviewTexture(Landroid/graphics/SurfaceTexture;)V
    invoke-virtual {v6, v5}, Landroid/hardware/Camera;->setPreviewCallback(Landroid/hardware/Camera$PreviewCallback;)V
    invoke-virtual {v6}, Landroid/hardware/Camera;->startPreview()V

    sget-object v0, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v1, "ALPHAMINI_VIDEO_BRIDGE_READY"
    invoke-virtual {v0, v1}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V

    invoke-static {}, Landroid/os/Looper;->loop()V
    return-void

    :size_ignore
    move-exception v0
    goto :size_ready

    :bad_args
    sget-object v0, Ljava/lang/System;->err:Ljava/io/PrintStream;
    const-string v1, "usage: VideoBridge <host> <port> [cameraId]"
    invoke-virtual {v0, v1}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V
    return-void

    :camera_failed
    new-instance v0, Ljava/lang/RuntimeException;
    const-string v1, "Camera.open returned null"
    invoke-direct {v0, v1}, Ljava/lang/RuntimeException;-><init>(Ljava/lang/String;)V
    throw v0

    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :catch_all

    :catch_all
    move-exception v0
    invoke-virtual {v0}, Ljava/lang/Throwable;->printStackTrace()V
    return-void
.end method
