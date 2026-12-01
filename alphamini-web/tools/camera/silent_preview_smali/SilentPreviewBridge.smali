.class public LSilentPreviewBridge;
.super Ljava/lang/Object;
.implements Landroid/content/ServiceConnection;

.field public static out:Ljava/io/DataOutputStream;
.field public static service:Landroid/os/Messenger;
.field public static ctx:Landroid/content/Context;
.field public static appName:Ljava/lang/String;

.method public constructor <init>()V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method

.method public static main([Ljava/lang/String;)V
    .locals 10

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

    new-instance v4, Ljava/net/Socket;
    invoke-direct {v4, v2, v3}, Ljava/net/Socket;-><init>(Ljava/lang/String;I)V

    new-instance v5, Ljava/io/DataOutputStream;
    invoke-virtual {v4}, Ljava/net/Socket;->getOutputStream()Ljava/io/OutputStream;
    move-result-object v6
    invoke-direct {v5, v6}, Ljava/io/DataOutputStream;-><init>(Ljava/io/OutputStream;)V
    sput-object v5, LSilentPreviewBridge;->out:Ljava/io/DataOutputStream;

    const v6, 0x414d5350
    invoke-virtual {v5, v6}, Ljava/io/DataOutputStream;->writeInt(I)V
    invoke-virtual {v5}, Ljava/io/DataOutputStream;->flush()V

    const-string v6, "alphamini-web-preview"
    sput-object v6, LSilentPreviewBridge;->appName:Ljava/lang/String;

    invoke-static {}, Landroid/app/ActivityThread;->systemMain()Landroid/app/ActivityThread;
    move-result-object v6
    invoke-virtual {v6}, Landroid/app/ActivityThread;->getSystemContext()Landroid/app/ContextImpl;
    move-result-object v7
    sput-object v7, LSilentPreviewBridge;->ctx:Landroid/content/Context;

    new-instance v8, Landroid/content/Intent;
    invoke-direct {v8}, Landroid/content/Intent;-><init>()V
    const-string v0, "com.ubtechinc.sauron"
    const-string v1, "com.ubtechinc.sauron.service.CameraService"
    invoke-virtual {v8, v0, v1}, Landroid/content/Intent;->setClassName(Ljava/lang/String;Ljava/lang/String;)Landroid/content/Intent;
    move-result-object v8

    new-instance v9, LSilentPreviewBridge;
    invoke-direct {v9}, LSilentPreviewBridge;-><init>()V
    const/4 v0, 0x1
    invoke-virtual {v7, v8, v9, v0}, Landroid/content/Context;->bindService(Landroid/content/Intent;Landroid/content/ServiceConnection;I)Z
    move-result v0
    if-eqz v0, :bind_failed

    invoke-static {}, Landroid/os/Looper;->loop()V
    return-void

:bind_failed
    const-string v0, "SilentPreviewBridge"
    const-string v1, "bindService returned false"
    invoke-static {v0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I
    return-void

:bad_args
    const-string v0, "SilentPreviewBridge"
    const-string v1, "usage: SilentPreviewBridge <pc-ip> <port>"
    invoke-static {v0, v1}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;)I
    return-void
.end method

.method public onServiceConnected(Landroid/content/ComponentName;Landroid/os/IBinder;)V
    .locals 6

    new-instance v0, Landroid/os/Messenger;
    invoke-direct {v0, p2}, Landroid/os/Messenger;-><init>(Landroid/os/IBinder;)V
    sput-object v0, LSilentPreviewBridge;->service:Landroid/os/Messenger;

    new-instance v1, LFrameHandler;
    invoke-static {}, Landroid/os/Looper;->myLooper()Landroid/os/Looper;
    move-result-object v2
    invoke-direct {v1, v2}, LFrameHandler;-><init>(Landroid/os/Looper;)V

    new-instance v2, Landroid/os/Messenger;
    invoke-direct {v2, v1}, Landroid/os/Messenger;-><init>(Landroid/os/Handler;)V

    invoke-static {}, Landroid/os/Message;->obtain()Landroid/os/Message;
    move-result-object v3
    const/4 v4, 0x1
    iput v4, v3, Landroid/os/Message;->what:I
    iput-object v2, v3, Landroid/os/Message;->replyTo:Landroid/os/Messenger;

    new-instance v4, Landroid/os/Bundle;
    invoke-direct {v4}, Landroid/os/Bundle;-><init>()V
    const-string v5, "CAPTURE_TEMPLATE_TYPE"
    const/4 v1, 0x1
    invoke-virtual {v4, v5, v1}, Landroid/os/Bundle;->putInt(Ljava/lang/String;I)V
    const-string v5, "APP_NAME"
    sget-object v1, LSilentPreviewBridge;->appName:Ljava/lang/String;
    invoke-virtual {v4, v5, v1}, Landroid/os/Bundle;->putString(Ljava/lang/String;Ljava/lang/String;)V
    const-string v5, "PID"
    invoke-static {}, Landroid/os/Process;->myPid()I
    move-result v1
    invoke-virtual {v4, v5, v1}, Landroid/os/Bundle;->putInt(Ljava/lang/String;I)V
    invoke-virtual {v3, v4}, Landroid/os/Message;->setData(Landroid/os/Bundle;)V

    :try_start
    invoke-virtual {v0, v3}, Landroid/os/Messenger;->send(Landroid/os/Message;)V
    :try_end
    .catch Landroid/os/RemoteException; {:try_start .. :try_end} :catch

    return-void

:catch
    move-exception v0
    const-string v1, "SilentPreviewBridge"
    const-string v2, "preview start send failed"
    invoke-static {v1, v2, v0}, Landroid/util/Log;->e(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Throwable;)I
    return-void
.end method

.method public onServiceDisconnected(Landroid/content/ComponentName;)V
    .locals 1
    const/4 v0, 0x0
    sput-object v0, LSilentPreviewBridge;->service:Landroid/os/Messenger;
    return-void
.end method

.method public static stopCapture()V
    .locals 5
    sget-object v0, LSilentPreviewBridge;->service:Landroid/os/Messenger;
    if-eqz v0, :done
    invoke-static {}, Landroid/os/Message;->obtain()Landroid/os/Message;
    move-result-object v1
    const/4 v2, 0x2
    iput v2, v1, Landroid/os/Message;->what:I
    new-instance v2, Landroid/os/Bundle;
    invoke-direct {v2}, Landroid/os/Bundle;-><init>()V
    const-string v3, "APP_NAME"
    sget-object v4, LSilentPreviewBridge;->appName:Ljava/lang/String;
    invoke-virtual {v2, v3, v4}, Landroid/os/Bundle;->putString(Ljava/lang/String;Ljava/lang/String;)V
    invoke-virtual {v1, v2}, Landroid/os/Message;->setData(Landroid/os/Bundle;)V
    :try_start
    invoke-virtual {v0, v1}, Landroid/os/Messenger;->send(Landroid/os/Message;)V
    :try_end
    .catch Landroid/os/RemoteException; {:try_start .. :try_end} :done
:done
    return-void
.end method
