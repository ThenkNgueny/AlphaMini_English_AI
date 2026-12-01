.class public LSilentSauronShot;
.super Ljava/lang/Object;

.method public static main([Ljava/lang/String;)V
    .registers 16

    :try_start
    new-instance v0, Landroid/os/Bundle;
    invoke-direct {v0}, Landroid/os/Bundle;-><init>()V
    const-string v1, "playingTips"
    const/4 v2, 0x0
    invoke-virtual {v0, v1, v2}, Landroid/os/Bundle;->putBoolean(Ljava/lang/String;Z)V

    invoke-static {v0}, Lcom/ubtrobot/master/transport/message/parcel/ParcelableParam;->create(Landroid/os/Parcelable;)Lcom/ubtrobot/master/transport/message/parcel/ParcelableParam;
    move-result-object v3

    new-instance v4, Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestContext$Builder;
    const-string v5, "service"
    const-string v6, "camera-common-service"
    invoke-direct {v4, v5, v6}, Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestContext$Builder;-><init>(Ljava/lang/String;Ljava/lang/String;)V

    const-string v5, "global-context"
    invoke-virtual {v4, v5}, Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestContext$Builder;->setRequesterType(Ljava/lang/String;)Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestContext$Builder;
    move-result-object v4

    const-string v5, "com.ubt.pccodemao"
    invoke-virtual {v4, v5}, Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestContext$Builder;->setRequester(Ljava/lang/String;)Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestContext$Builder;
    move-result-object v4

    const-string v5, "com.ubt.alphamini.facedetector"
    invoke-virtual {v4, v5}, Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestContext$Builder;->setResponderPackage(Ljava/lang/String;)Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestContext$Builder;
    move-result-object v4

    invoke-virtual {v4}, Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestContext$Builder;->build()Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestContext;
    move-result-object v4

    new-instance v5, Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestConfig$Builder;
    invoke-direct {v5}, Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestConfig$Builder;-><init>()V

    const/4 v6, 0x0
    invoke-virtual {v5, v6}, Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestConfig$Builder;->setHasCallback(Z)Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestConfig$Builder;
    move-result-object v5

    invoke-virtual {v5, v6}, Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestConfig$Builder;->setStickily(Z)Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestConfig$Builder;
    move-result-object v5

    const/16 v6, 0x2710
    invoke-virtual {v5, v6}, Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestConfig$Builder;->setTimeout(I)Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestConfig$Builder;
    move-result-object v5

    invoke-virtual {v5}, Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestConfig$Builder;->build()Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestConfig;
    move-result-object v5

    new-instance v6, Lcom/ubtrobot/master/transport/message/parcel/ParcelRequest;
    const-string v7, "/api/camera/take_picture_Immediately"
    invoke-direct {v6, v4, v5, v7, v3}, Lcom/ubtrobot/master/transport/message/parcel/ParcelRequest;-><init>(Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestContext;Lcom/ubtrobot/master/transport/message/parcel/ParcelRequestConfig;Ljava/lang/String;Lcom/ubtrobot/master/transport/message/parcel/AbstractParam;)V

    new-instance v7, Landroid/content/Intent;
    invoke-direct {v7}, Landroid/content/Intent;-><init>()V

    new-instance v8, Landroid/content/ComponentName;
    const-string v9, "com.ubt.alphamini.facedetector"
    const-string v10, "com.ubtechinc.sauron.service.CameraCommonService"
    invoke-direct {v8, v9, v10}, Landroid/content/ComponentName;-><init>(Ljava/lang/String;Ljava/lang/String;)V

    invoke-virtual {v7, v8}, Landroid/content/Intent;->setComponent(Landroid/content/ComponentName;)Landroid/content/Intent;
    move-result-object v7

    const-string v8, "master.intent.extra.request"
    invoke-virtual {v7, v8, v6}, Landroid/content/Intent;->putExtra(Ljava/lang/String;Landroid/os/Parcelable;)Landroid/content/Intent;
    move-result-object v7

    invoke-static {}, Landroid/app/ActivityManagerNative;->getDefault()Landroid/app/IActivityManager;
    move-result-object v8

    const/4 v9, 0x0
    move-object v10, v7
    const/4 v11, 0x0
    const-string v12, "com.ubt.pccodemao"
    const/4 v13, 0x0
    invoke-interface/range {v8 .. v13}, Landroid/app/IActivityManager;->startService(Landroid/app/IApplicationThread;Landroid/content/Intent;Ljava/lang/String;Ljava/lang/String;I)Landroid/content/ComponentName;
    move-result-object v14

    sget-object v15, Ljava/lang/System;->out:Ljava/io/PrintStream;
    new-instance v13, Ljava/lang/StringBuilder;
    invoke-direct {v13}, Ljava/lang/StringBuilder;-><init>()V
    const-string v0, "SILENT_SAURON_START="
    invoke-virtual {v13, v0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    move-result-object v13
    invoke-static {v14}, Ljava/lang/String;->valueOf(Ljava/lang/Object;)Ljava/lang/String;
    move-result-object v0
    invoke-virtual {v13, v0}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;
    move-result-object v13
    invoke-virtual {v13}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;
    move-result-object v13
    invoke-virtual {v15, v13}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V

    const-wide/16 v0, 0xbb8
    invoke-static {v0, v1}, Ljava/lang/Thread;->sleep(J)V
    return-void

    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :caught

    :caught
    move-exception v0
    invoke-virtual {v0}, Ljava/lang/Throwable;->printStackTrace()V
    return-void
.end method
