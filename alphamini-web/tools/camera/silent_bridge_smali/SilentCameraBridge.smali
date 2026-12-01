.class public LSilentCameraBridge;
.super Landroid/os/Handler;
.implements Landroid/content/ServiceConnection;

.field private context:Landroid/content/Context;
.field private messenger:Landroid/os/Messenger;
.field private reply:Landroid/os/Messenger;
.field private out:Ljava/io/DataOutputStream;
.field private socket:Ljava/net/Socket;
.field private lastSent:J
.field private appName:Ljava/lang/String;

.method public constructor <init>(Landroid/content/Context;Ljava/lang/String;I)V
    .registers 8

    invoke-direct {p0}, Landroid/os/Handler;-><init>()V
    iput-object p1, p0, LSilentCameraBridge;->context:Landroid/content/Context;

    const-string v0, "alphamini-web-preview"
    iput-object v0, p0, LSilentCameraBridge;->appName:Ljava/lang/String;

    new-instance v0, Ljava/net/Socket;
    invoke-direct {v0, p2, p3}, Ljava/net/Socket;-><init>(Ljava/lang/String;I)V
    iput-object v0, p0, LSilentCameraBridge;->socket:Ljava/net/Socket;

    const/4 v1, 0x1
    invoke-virtual {v0, v1}, Ljava/net/Socket;->setTcpNoDelay(Z)V

    new-instance v1, Ljava/io/BufferedOutputStream;
    invoke-virtual {v0}, Ljava/net/Socket;->getOutputStream()Ljava/io/OutputStream;
    move-result-object v2
    const v3, 0x20000
    invoke-direct {v1, v2, v3}, Ljava/io/BufferedOutputStream;-><init>(Ljava/io/OutputStream;I)V

    new-instance v2, Ljava/io/DataOutputStream;
    invoke-direct {v2, v1}, Ljava/io/DataOutputStream;-><init>(Ljava/io/OutputStream;)V
    iput-object v2, p0, LSilentCameraBridge;->out:Ljava/io/DataOutputStream;

    const v1, 0x414d5650
    invoke-virtual {v2, v1}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v2}, Ljava/io/DataOutputStream;->flush()V

    new-instance v1, Landroid/os/Messenger;
    invoke-direct {v1, p0}, Landroid/os/Messenger;-><init>(Landroid/os/Handler;)V
    iput-object v1, p0, LSilentCameraBridge;->reply:Landroid/os/Messenger;

    const-wide/16 v1, 0x0
    iput-wide v1, p0, LSilentCameraBridge;->lastSent:J
    return-void
.end method

.method public start()Z
    .registers 6

    new-instance v0, Landroid/content/Intent;
    invoke-direct {v0}, Landroid/content/Intent;-><init>()V

    new-instance v1, Landroid/content/ComponentName;
    const-string v2, "com.ubt.alphamini.facedetector"
    const-string v3, "com.ubtechinc.sauron.service.CameraService"
    invoke-direct {v1, v2, v3}, Landroid/content/ComponentName;-><init>(Ljava/lang/String;Ljava/lang/String;)V

    invoke-virtual {v0, v1}, Landroid/content/Intent;->setComponent(Landroid/content/ComponentName;)Landroid/content/Intent;
    move-result-object v0

    iget-object v1, p0, LSilentCameraBridge;->context:Landroid/content/Context;
    const/4 v2, 0x1
    invoke-virtual {v1, v0, p0, v2}, Landroid/content/Context;->bindService(Landroid/content/Intent;Landroid/content/ServiceConnection;I)Z
    move-result v0
    return v0
.end method

.method public onServiceConnected(Landroid/content/ComponentName;Landroid/os/IBinder;)V
    .registers 9

    :try_start
    new-instance v0, Landroid/os/Messenger;
    invoke-direct {v0, p2}, Landroid/os/Messenger;-><init>(Landroid/os/IBinder;)V
    iput-object v0, p0, LSilentCameraBridge;->messenger:Landroid/os/Messenger;

    invoke-static {}, Landroid/os/Message;->obtain()Landroid/os/Message;
    move-result-object v1
    const/4 v2, 0x1
    iput v2, v1, Landroid/os/Message;->what:I

    new-instance v2, Landroid/os/Bundle;
    invoke-direct {v2}, Landroid/os/Bundle;-><init>()V

    const-string v3, "CAPTURE_TEMPLATE_TYPE"
    const/4 v4, 0x1
    invoke-virtual {v2, v3, v4}, Landroid/os/Bundle;->putInt(Ljava/lang/String;I)V

    const-string v3, "APP_NAME"
    iget-object v4, p0, LSilentCameraBridge;->appName:Ljava/lang/String;
    invoke-virtual {v2, v3, v4}, Landroid/os/Bundle;->putString(Ljava/lang/String;Ljava/lang/String;)V

    const-string v3, "PID"
    invoke-static {}, Landroid/os/Process;->myPid()I
    move-result v4
    invoke-virtual {v2, v3, v4}, Landroid/os/Bundle;->putInt(Ljava/lang/String;I)V

    invoke-virtual {v1, v2}, Landroid/os/Message;->setData(Landroid/os/Bundle;)V
    iget-object v2, p0, LSilentCameraBridge;->reply:Landroid/os/Messenger;
    iput-object v2, v1, Landroid/os/Message;->replyTo:Landroid/os/Messenger;

    invoke-virtual {v0, v1}, Landroid/os/Messenger;->send(Landroid/os/Message;)V

    sget-object v0, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v1, "ALPHAMINI_SILENT_BRIDGE_BOUND"
    invoke-virtual {v0, v1}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V
    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :catch_all
    return-void

    :catch_all
    move-exception v0
    invoke-virtual {v0}, Ljava/lang/Throwable;->printStackTrace()V
    invoke-direct {p0}, LSilentCameraBridge;->shutdown()V
    return-void
.end method

.method public onServiceDisconnected(Landroid/content/ComponentName;)V
    .registers 3
    const/4 v0, 0x0
    iput-object v0, p0, LSilentCameraBridge;->messenger:Landroid/os/Messenger;
    return-void
.end method

.method public handleMessage(Landroid/os/Message;)V
    .registers 16

    iget v0, p1, Landroid/os/Message;->what:I
    const/16 v1, 0x8
    if-ne v0, v1, :done

    :try_start
    invoke-static {}, Ljava/lang/System;->currentTimeMillis()J
    move-result-wide v0
    iget-wide v2, p0, LSilentCameraBridge;->lastSent:J
    sub-long v4, v0, v2
    const-wide/16 v2, 0x64
    cmp-long v6, v4, v2
    if-ltz v6, :done
    iput-wide v0, p0, LSilentCameraBridge;->lastSent:J

    iget v1, p1, Landroid/os/Message;->arg1:I
    iget v2, p1, Landroid/os/Message;->arg2:I
    if-lez v1, :done
    if-lez v2, :done

    invoke-virtual {p1}, Landroid/os/Message;->getData()Landroid/os/Bundle;
    move-result-object v0
    const-string v3, "CAPTURE_DATA"
    invoke-virtual {v0, v3}, Landroid/os/Bundle;->getByteArray(Ljava/lang/String;)[B
    move-result-object v4
    if-eqz v4, :done

    new-instance v5, Landroid/graphics/YuvImage;
    move-object v6, v4
    const/16 v7, 0x11
    move v8, v1
    move v9, v2
    const/4 v10, 0x0
    invoke-direct/range {v5 .. v10}, Landroid/graphics/YuvImage;-><init>([BIII[I)V

    new-instance v6, Ljava/io/ByteArrayOutputStream;
    const v7, 0x10000
    invoke-direct {v6, v7}, Ljava/io/ByteArrayOutputStream;-><init>(I)V

    new-instance v7, Landroid/graphics/Rect;
    const/4 v8, 0x0
    invoke-direct {v7, v8, v8, v1, v2}, Landroid/graphics/Rect;-><init>(IIII)V

    const/16 v8, 0x3c
    invoke-virtual {v5, v7, v8, v6}, Landroid/graphics/YuvImage;->compressToJpeg(Landroid/graphics/Rect;ILjava/io/OutputStream;)Z
    move-result v5
    if-eqz v5, :done

    invoke-virtual {v6}, Ljava/io/ByteArrayOutputStream;->toByteArray()[B
    move-result-object v5
    array-length v6, v5

    iget-object v7, p0, LSilentCameraBridge;->out:Ljava/io/DataOutputStream;
    invoke-virtual {v7, v1}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v7, v2}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v7, v6}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v7, v5}, Ljava/io/DataOutputStream;->write([B)V
    invoke-virtual {v7}, Ljava/io/DataOutputStream;->flush()V
    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :catch_all

    goto :done

    :catch_all
    move-exception v0
    invoke-virtual {v0}, Ljava/lang/Throwable;->printStackTrace()V
    invoke-direct {p0}, LSilentCameraBridge;->shutdown()V

    :done
    return-void
.end method

.method private shutdown()V
    .registers 7

    :try_msg
    iget-object v0, p0, LSilentCameraBridge;->messenger:Landroid/os/Messenger;
    if-eqz v0, :after_msg
    invoke-static {}, Landroid/os/Message;->obtain()Landroid/os/Message;
    move-result-object v1
    const/4 v2, 0x2
    iput v2, v1, Landroid/os/Message;->what:I
    new-instance v2, Landroid/os/Bundle;
    invoke-direct {v2}, Landroid/os/Bundle;-><init>()V
    const-string v3, "APP_NAME"
    iget-object v4, p0, LSilentCameraBridge;->appName:Ljava/lang/String;
    invoke-virtual {v2, v3, v4}, Landroid/os/Bundle;->putString(Ljava/lang/String;Ljava/lang/String;)V
    invoke-virtual {v1, v2}, Landroid/os/Message;->setData(Landroid/os/Bundle;)V
    invoke-virtual {v0, v1}, Landroid/os/Messenger;->send(Landroid/os/Message;)V
    :try_msg_end
    .catch Ljava/lang/Throwable; {:try_msg .. :try_msg_end} :after_msg

    :after_msg
    :try_unbind
    iget-object v0, p0, LSilentCameraBridge;->context:Landroid/content/Context;
    invoke-virtual {v0, p0}, Landroid/content/Context;->unbindService(Landroid/content/ServiceConnection;)V
    :try_unbind_end
    .catch Ljava/lang/Throwable; {:try_unbind .. :try_unbind_end} :after_unbind

    :after_unbind
    :try_close
    iget-object v0, p0, LSilentCameraBridge;->out:Ljava/io/DataOutputStream;
    if-eqz v0, :skip_out
    invoke-virtual {v0}, Ljava/io/DataOutputStream;->close()V
    :skip_out
    iget-object v0, p0, LSilentCameraBridge;->socket:Ljava/net/Socket;
    if-eqz v0, :skip_socket
    invoke-virtual {v0}, Ljava/net/Socket;->close()V
    :skip_socket
    :try_close_end
    .catch Ljava/lang/Throwable; {:try_close .. :try_close_end} :after_close

    :after_close
    invoke-static {}, Landroid/os/Looper;->myLooper()Landroid/os/Looper;
    move-result-object v0
    if-eqz v0, :done
    invoke-virtual {v0}, Landroid/os/Looper;->quit()V
    :done
    return-void
.end method

.method public static main([Ljava/lang/String;)V
    .registers 12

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

    invoke-static {}, Landroid/os/Looper;->prepare()V

    invoke-static {}, Landroid/app/ActivityThread;->systemMain()Landroid/app/ActivityThread;
    move-result-object v4
    invoke-virtual {v4}, Landroid/app/ActivityThread;->getSystemContext()Landroid/app/ContextImpl;
    move-result-object v5
    const-string v6, "com.ubt.pccodemao"
    const/4 v7, 0x0
    invoke-virtual {v5, v6, v7}, Landroid/content/Context;->createPackageContext(Ljava/lang/String;I)Landroid/content/Context;
    move-result-object v5

    new-instance v6, LSilentCameraBridge;
    invoke-direct {v6, v5, v2, v3}, LSilentCameraBridge;-><init>(Landroid/content/Context;Ljava/lang/String;I)V

    invoke-virtual {v6}, LSilentCameraBridge;->start()Z
    move-result v7
    if-eqz v7, :bind_failed

    sget-object v7, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v8, "ALPHAMINI_SILENT_BRIDGE_BINDING"
    invoke-virtual {v7, v8}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V

    invoke-static {}, Landroid/os/Looper;->loop()V
    return-void

    :bind_failed
    new-instance v7, Ljava/lang/RuntimeException;
    const-string v8, "bindService returned false"
    invoke-direct {v7, v8}, Ljava/lang/RuntimeException;-><init>(Ljava/lang/String;)V
    throw v7

    :bad_args
    new-instance v7, Ljava/lang/IllegalArgumentException;
    const-string v8, "usage: SilentCameraBridge <host> <port>"
    invoke-direct {v7, v8}, Ljava/lang/IllegalArgumentException;-><init>(Ljava/lang/String;)V
    throw v7

    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :catch_all

    :catch_all
    move-exception v0
    invoke-virtual {v0}, Ljava/lang/Throwable;->printStackTrace()V
    return-void
.end method
