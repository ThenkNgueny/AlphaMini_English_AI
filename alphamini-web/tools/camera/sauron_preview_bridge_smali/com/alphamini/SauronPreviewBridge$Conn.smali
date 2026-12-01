.class public final Lcom/alphamini/SauronPreviewBridge$Conn;
.super Ljava/lang/Object;
.implements Landroid/content/ServiceConnection;

.method public constructor <init>()V
    .locals 0
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method

.method public onServiceConnected(Landroid/content/ComponentName;Landroid/os/IBinder;)V
    .locals 7
    :try_start
    new-instance v0, Landroid/os/Messenger;
    invoke-direct {v0, p2}, Landroid/os/Messenger;-><init>(Landroid/os/IBinder;)V
    sput-object v0, Lcom/alphamini/SauronPreviewBridge;->remote:Landroid/os/Messenger;

    invoke-static {}, Landroid/os/Message;->obtain()Landroid/os/Message;
    move-result-object v1
    const/4 v2, 0x1
    iput v2, v1, Landroid/os/Message;->what:I

    new-instance v3, Landroid/os/Bundle;
    invoke-direct {v3}, Landroid/os/Bundle;-><init>()V

    const-string v4, "CAPTURE_TEMPLATE_TYPE"
    const/4 v5, 0x1
    invoke-virtual {v3, v4, v5}, Landroid/os/Bundle;->putInt(Ljava/lang/String;I)V

    const-string v4, "APP_NAME"
    sget-object v5, Lcom/alphamini/SauronPreviewBridge;->appName:Ljava/lang/String;
    invoke-virtual {v3, v4, v5}, Landroid/os/Bundle;->putString(Ljava/lang/String;Ljava/lang/String;)V

    const-string v4, "PID"
    invoke-static {}, Landroid/os/Process;->myPid()I
    move-result v5
    invoke-virtual {v3, v4, v5}, Landroid/os/Bundle;->putInt(Ljava/lang/String;I)V

    invoke-virtual {v1, v3}, Landroid/os/Message;->setData(Landroid/os/Bundle;)V
    sget-object v6, Lcom/alphamini/SauronPreviewBridge;->reply:Landroid/os/Messenger;
    iput-object v6, v1, Landroid/os/Message;->replyTo:Landroid/os/Messenger;
    invoke-virtual {v0, v1}, Landroid/os/Messenger;->send(Landroid/os/Message;)V

    sget-object v0, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v1, "SAURON_PREVIEW_SUBSCRIBED"
    invoke-virtual {v0, v1}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V
    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :catch_all
    return-void

    :catch_all
    move-exception v0
    invoke-virtual {v0}, Ljava/lang/Throwable;->printStackTrace()V
    invoke-static {}, Lcom/alphamini/SauronPreviewBridge;->shutdown()V
    return-void
.end method

.method public onServiceDisconnected(Landroid/content/ComponentName;)V
    .locals 1
    const/4 v0, 0x0
    sput-object v0, Lcom/alphamini/SauronPreviewBridge;->remote:Landroid/os/Messenger;
    invoke-static {}, Lcom/alphamini/SauronPreviewBridge;->shutdown()V
    return-void
.end method
