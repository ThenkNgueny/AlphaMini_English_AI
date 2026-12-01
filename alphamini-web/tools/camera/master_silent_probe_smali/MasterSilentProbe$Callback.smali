.class public LMasterSilentProbe$Callback;
.super Ljava/lang/Object;
.implements Lcom/ubtrobot/transport/message/StickyResponseCallback;

.method public constructor <init>()V
    .registers 1
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method

.method public onResponseStickily(Lcom/ubtrobot/transport/message/Request;Lcom/ubtrobot/transport/message/Response;)V
    .registers 3
    return-void
.end method

.method public onResponseCompletely(Lcom/ubtrobot/transport/message/Request;Lcom/ubtrobot/transport/message/Response;)V
    .registers 7
    :try_start
    invoke-virtual {p2}, Lcom/ubtrobot/transport/message/Response;->getParam()Lcom/ubtrobot/transport/message/Param;
    move-result-object v0
    const-class v1, Landroid/os/Bundle;
    invoke-static {v0, v1}, Lcom/ubtrobot/master/transport/message/parcel/ParcelableParam;->from(Lcom/ubtrobot/transport/message/Param;Ljava/lang/Class;)Lcom/ubtrobot/master/transport/message/parcel/ParcelableParam;
    move-result-object v0
    invoke-virtual {v0}, Lcom/ubtrobot/master/transport/message/parcel/ParcelableParam;->getParcelable()Landroid/os/Parcelable;
    move-result-object v0
    check-cast v0, Landroid/os/Bundle;
    const-string v1, "path"
    invoke-virtual {v0, v1}, Landroid/os/Bundle;->getString(Ljava/lang/String;)Ljava/lang/String;
    move-result-object v0
    sget-object v1, Ljava/lang/System;->out:Ljava/io/PrintStream;
    new-instance v2, Ljava/lang/StringBuilder;
    invoke-direct {v2}, Ljava/lang/StringBuilder;-><init>()V
    const-string v3, "SILENT_PATH="
    invoke-virtual {v2, v3}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    move-result-object v2
    invoke-virtual {v2, v0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    move-result-object v2
    invoke-virtual {v2}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;
    move-result-object v2
    invoke-virtual {v1, v2}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V
    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :caught
    goto :quit
    :caught
    move-exception v0
    invoke-virtual {v0}, Ljava/lang/Throwable;->printStackTrace()V
    :quit
    invoke-static {}, Landroid/os/Looper;->myLooper()Landroid/os/Looper;
    move-result-object v0
    if-eqz v0, :done
    invoke-virtual {v0}, Landroid/os/Looper;->quit()V
    :done
    return-void
.end method

.method public onFailure(Lcom/ubtrobot/transport/message/Request;Lcom/ubtrobot/transport/message/CallException;)V
    .registers 6
    sget-object v0, Ljava/lang/System;->err:Ljava/io/PrintStream;
    new-instance v1, Ljava/lang/StringBuilder;
    invoke-direct {v1}, Ljava/lang/StringBuilder;-><init>()V
    const-string v2, "SILENT_FAIL="
    invoke-virtual {v1, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    move-result-object v1
    invoke-virtual {p2}, Ljava/lang/Throwable;->getMessage()Ljava/lang/String;
    move-result-object v2
    invoke-virtual {v1, v2}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    move-result-object v1
    invoke-virtual {v1}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;
    move-result-object v1
    invoke-virtual {v0, v1}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V
    invoke-static {}, Landroid/os/Looper;->myLooper()Landroid/os/Looper;
    move-result-object v0
    if-eqz v0, :done
    invoke-virtual {v0}, Landroid/os/Looper;->quit()V
    :done
    return-void
.end method
