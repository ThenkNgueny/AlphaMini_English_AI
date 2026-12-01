.class public final Lcom/alphamini/SauronPreviewBridge;
.super Ljava/lang/Object;

.field public static appName:Ljava/lang/String;
.field public static conn:Landroid/content/ServiceConnection;
.field public static ctx:Landroid/content/Context;
.field public static lastSent:J
.field public static out:Ljava/io/DataOutputStream;
.field public static remote:Landroid/os/Messenger;
.field public static reply:Landroid/os/Messenger;
.field public static stopping:Z

.method public constructor <init>()V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method

.method public static main([Ljava/lang/String;)V
    .locals 12

    :try_start
    array-length v0, p0
    const/4 v1, 0x2
    if-lt v0, v1, :bad_args

    invoke-static {}, Landroid/os/Looper;->prepare()V

    const/4 v0, 0x0
    aget-object v2, p0, v0
    const/4 v0, 0x1
    aget-object v3, p0, v0
    invoke-static {v3}, Ljava/lang/Integer;->parseInt(Ljava/lang/String;)I
    move-result v3

    new-instance v4, Ljava/net/Socket;
    invoke-direct {v4, v2, v3}, Ljava/net/Socket;-><init>(Ljava/lang/String;I)V
    const/4 v0, 0x1
    invoke-virtual {v4, v0}, Ljava/net/Socket;->setTcpNoDelay(Z)V

    new-instance v5, Ljava/io/BufferedOutputStream;
    invoke-virtual {v4}, Ljava/net/Socket;->getOutputStream()Ljava/io/OutputStream;
    move-result-object v6
    const v7, 0x40000
    invoke-direct {v5, v6, v7}, Ljava/io/BufferedOutputStream;-><init>(Ljava/io/OutputStream;I)V

    new-instance v6, Ljava/io/DataOutputStream;
    invoke-direct {v6, v5}, Ljava/io/DataOutputStream;-><init>(Ljava/io/OutputStream;)V
    sput-object v6, Lcom/alphamini/SauronPreviewBridge;->out:Ljava/io/DataOutputStream;

    const v7, 0x414d5350
    invoke-virtual {v6, v7}, Ljava/io/DataOutputStream;->writeInt(I)V
    const/4 v7, 0x1
    invoke-virtual {v6, v7}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v6}, Ljava/io/DataOutputStream;->flush()V

    const-string v0, "alphamini-web-preview"
    sput-object v0, Lcom/alphamini/SauronPreviewBridge;->appName:Ljava/lang/String;

    invoke-static {}, Landroid/app/ActivityThread;->systemMain()Landroid/app/ActivityThread;
    move-result-object v7
    invoke-virtual {v7}, Landroid/app/ActivityThread;->getSystemContext()Landroid/app/ContextImpl;
    move-result-object v8
    sput-object v8, Lcom/alphamini/SauronPreviewBridge;->ctx:Landroid/content/Context;

    new-instance v9, Lcom/alphamini/SauronPreviewBridge$FrameHandler;
    invoke-static {}, Landroid/os/Looper;->myLooper()Landroid/os/Looper;
    move-result-object v10
    invoke-direct {v9, v10}, Lcom/alphamini/SauronPreviewBridge$FrameHandler;-><init>(Landroid/os/Looper;)V

    new-instance v10, Landroid/os/Messenger;
    invoke-direct {v10, v9}, Landroid/os/Messenger;-><init>(Landroid/os/Handler;)V
    sput-object v10, Lcom/alphamini/SauronPreviewBridge;->reply:Landroid/os/Messenger;

    new-instance v9, Lcom/alphamini/SauronPreviewBridge$Conn;
    invoke-direct {v9}, Lcom/alphamini/SauronPreviewBridge$Conn;-><init>()V
    sput-object v9, Lcom/alphamini/SauronPreviewBridge;->conn:Landroid/content/ServiceConnection;

    new-instance v10, Landroid/content/Intent;
    invoke-direct {v10}, Landroid/content/Intent;-><init>()V

    new-instance v11, Landroid/content/ComponentName;
    const-string v0, "com.ubt.alphamini.facedetector"
    const-string v1, "com.ubtechinc.sauron.service.CameraService"
    invoke-direct {v11, v0, v1}, Landroid/content/ComponentName;-><init>(Ljava/lang/String;Ljava/lang/String;)V
    invoke-virtual {v10, v11}, Landroid/content/Intent;->setComponent(Landroid/content/ComponentName;)Landroid/content/Intent;

    const/4 v0, 0x1
    invoke-virtual {v8, v10, v9, v0}, Landroid/content/Context;->bindService(Landroid/content/Intent;Landroid/content/ServiceConnection;I)Z
    move-result v0
    if-nez v0, :bound_wait

    sget-object v0, Ljava/lang/System;->err:Ljava/io/PrintStream;
    const-string v1, "SAURON_PREVIEW_BIND_FAILED"
    invoke-virtual {v0, v1}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V
    invoke-static {}, Lcom/alphamini/SauronPreviewBridge;->shutdown()V
    return-void

    :bound_wait
    sget-object v0, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v1, "SAURON_PREVIEW_BINDING"
    invoke-virtual {v0, v1}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V
    invoke-static {}, Landroid/os/Looper;->loop()V
    return-void

    :bad_args
    sget-object v0, Ljava/lang/System;->err:Ljava/io/PrintStream;
    const-string v1, "usage: SauronPreviewBridge <host> <port>"
    invoke-virtual {v0, v1}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V
    return-void
    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :catch_all

    :catch_all
    move-exception v0
    invoke-virtual {v0}, Ljava/lang/Throwable;->printStackTrace()V
    invoke-static {}, Lcom/alphamini/SauronPreviewBridge;->shutdown()V
    return-void
.end method

.method public static shutdown()V
    .locals 6

    sget-boolean v0, Lcom/alphamini/SauronPreviewBridge;->stopping:Z
    if-nez v0, :done
    const/4 v0, 0x1
    sput-boolean v0, Lcom/alphamini/SauronPreviewBridge;->stopping:Z

    :try_stop
    sget-object v1, Lcom/alphamini/SauronPreviewBridge;->remote:Landroid/os/Messenger;
    if-eqz v1, :skip_stop

    invoke-static {}, Landroid/os/Message;->obtain()Landroid/os/Message;
    move-result-object v2
    const/4 v3, 0x2
    iput v3, v2, Landroid/os/Message;->what:I

    new-instance v3, Landroid/os/Bundle;
    invoke-direct {v3}, Landroid/os/Bundle;-><init>()V
    const-string v4, "APP_NAME"
    sget-object v5, Lcom/alphamini/SauronPreviewBridge;->appName:Ljava/lang/String;
    invoke-virtual {v3, v4, v5}, Landroid/os/Bundle;->putString(Ljava/lang/String;Ljava/lang/String;)V
    invoke-virtual {v2, v3}, Landroid/os/Message;->setData(Landroid/os/Bundle;)V
    invoke-virtual {v1, v2}, Landroid/os/Messenger;->send(Landroid/os/Message;)V
    :skip_stop
    :try_stop_end
    .catch Ljava/lang/Throwable; {:try_stop .. :try_stop_end} :ignore_stop

    :ignore_stop
    :try_unbind
    sget-object v1, Lcom/alphamini/SauronPreviewBridge;->ctx:Landroid/content/Context;
    sget-object v2, Lcom/alphamini/SauronPreviewBridge;->conn:Landroid/content/ServiceConnection;
    if-eqz v1, :skip_unbind
    if-eqz v2, :skip_unbind
    invoke-virtual {v1, v2}, Landroid/content/Context;->unbindService(Landroid/content/ServiceConnection;)V
    :skip_unbind
    :try_unbind_end
    .catch Ljava/lang/Throwable; {:try_unbind .. :try_unbind_end} :ignore_unbind

    :ignore_unbind
    :try_close
    sget-object v1, Lcom/alphamini/SauronPreviewBridge;->out:Ljava/io/DataOutputStream;
    if-eqz v1, :skip_close
    invoke-virtual {v1}, Ljava/io/DataOutputStream;->close()V
    :skip_close
    :try_close_end
    .catch Ljava/lang/Throwable; {:try_close .. :try_close_end} :ignore_close

    :ignore_close
    invoke-static {}, Landroid/os/Looper;->myLooper()Landroid/os/Looper;
    move-result-object v1
    if-eqz v1, :done
    invoke-virtual {v1}, Landroid/os/Looper;->quit()V

    :done
    return-void
.end method
