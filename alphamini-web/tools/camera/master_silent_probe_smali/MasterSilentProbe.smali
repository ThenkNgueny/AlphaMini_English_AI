.class public LMasterSilentProbe;
.super Ljava/lang/Object;

.method public static main([Ljava/lang/String;)V
    .registers 12
    :try_start
    invoke-static {}, Landroid/os/Looper;->prepare()V
    invoke-static {}, Landroid/app/ActivityThread;->systemMain()Landroid/app/ActivityThread;
    move-result-object v0
    invoke-virtual {v0}, Landroid/app/ActivityThread;->getSystemContext()Landroid/app/ContextImpl;
    move-result-object v1
    const-string v2, "com.ubt.pccodemao"
    const/4 v3, 0x0
    invoke-virtual {v1, v2, v3}, Landroid/content/Context;->createPackageContext(Ljava/lang/String;I)Landroid/content/Context;
    move-result-object v1
    new-instance v4, LStableContext;
    invoke-direct {v4, v1}, LStableContext;-><init>(Landroid/content/Context;)V
    invoke-static {v4}, Lcom/ubtrobot/master/Master;->initialize(Landroid/content/Context;)V
    invoke-static {}, Lcom/ubtrobot/master/Master;->get()Lcom/ubtrobot/master/Master;
    move-result-object v5
    invoke-virtual {v5}, Lcom/ubtrobot/master/Master;->getGlobalContext()Lcom/ubtrobot/master/context/MasterContext;
    move-result-object v5
    const-string v6, "com.ubt.pccodemao"
    const-string v7, "camera-common-service"
    invoke-interface {v5, v6, v7}, Lcom/ubtrobot/master/context/MasterContext;->createServiceProxy(Ljava/lang/String;Ljava/lang/String;)Lcom/ubtrobot/master/service/ServiceProxy;
    move-result-object v5
    new-instance v6, Landroid/os/Bundle;
    invoke-direct {v6}, Landroid/os/Bundle;-><init>()V
    const-string v7, "playingTips"
    const/4 v8, 0x0
    invoke-virtual {v6, v7, v8}, Landroid/os/Bundle;->putBoolean(Ljava/lang/String;Z)V
    invoke-static {v6}, Lcom/ubtrobot/master/transport/message/parcel/ParcelableParam;->create(Landroid/os/Parcelable;)Lcom/ubtrobot/master/transport/message/parcel/ParcelableParam;
    move-result-object v6
    new-instance v7, LMasterSilentProbe$Callback;
    invoke-direct {v7}, LMasterSilentProbe$Callback;-><init>()V
    const-string v8, "/api/camera/take_picture_Immediately"
    invoke-interface {v5, v8, v6, v7}, Lcom/ubtrobot/master/service/ServiceProxy;->callStickily(Ljava/lang/String;Lcom/ubtrobot/transport/message/Param;Lcom/ubtrobot/transport/message/StickyResponseCallback;)Lcom/ubtrobot/transport/message/Cancelable;
    move-result-object v5
    sget-object v6, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v7, "SILENT_CALL_SENT"
    invoke-virtual {v6, v7}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V
    invoke-static {}, Landroid/os/Looper;->loop()V
    return-void
    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :caught
    :caught
    move-exception v0
    invoke-virtual {v0}, Ljava/lang/Throwable;->printStackTrace()V
    return-void
.end method
