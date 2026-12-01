.class public Lcom/chatgpt/MasterVideoBridge;
.super Ljava/lang/Object;

.method public static main([Ljava/lang/String;)V
    .registers 12

    :try_start
    new-instance v0, Landroid/os/Bundle;
    invoke-direct {v0}, Landroid/os/Bundle;-><init>()V

    const-string v1, "userId"
    const-string v2, "alphamini-web-viewer"
    invoke-virtual {v0, v1, v2}, Landroid/os/Bundle;->putString(Ljava/lang/String;Ljava/lang/String;)V

    const-string v1, "platform"
    const-string v2, "alphamini-web"
    invoke-virtual {v0, v1, v2}, Landroid/os/Bundle;->putString(Ljava/lang/String;Ljava/lang/String;)V

    const-string v1, "version"
    const/4 v2, 0x2
    invoke-virtual {v0, v1, v2}, Landroid/os/Bundle;->putInt(Ljava/lang/String;I)V

    invoke-static {v0}, Lcom/ubtrobot/master/transport/message/parcel/ParcelableParam;->create(Landroid/os/Parcelable;)Lcom/ubtrobot/master/transport/message/parcel/ParcelableParam;
    move-result-object v3

    invoke-static {}, Lcom/ubtrobot/master/Master;->get()Lcom/ubtrobot/master/Master;
    move-result-object v4

    const-string v5, "robot:com.ubt.pccodemao"
    invoke-virtual {v4, v5}, Lcom/ubtrobot/master/Master;->getOrCreateInteractor(Ljava/lang/String;)Lcom/ubtrobot/master/interactor/MasterInteractor;
    move-result-object v6

    invoke-interface {v6}, Lcom/ubtrobot/master/interactor/MasterInteractor;->createSkillsProxy()Lcom/ubtrobot/master/skill/SkillsProxy;
    move-result-object v7

    sget-object v8, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v9, "MASTER_CALL_START"
    invoke-virtual {v8, v9}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V

    const-string v8, "/startavatar"
    invoke-interface {v7, v8, v3}, Lcom/ubtrobot/master/skill/SkillsProxy;->call(Ljava/lang/String;Lcom/ubtrobot/transport/message/Param;)Lcom/ubtrobot/transport/message/Response;
    move-result-object v8

    invoke-interface {v8}, Lcom/ubtrobot/transport/message/Response;->getParam()Lcom/ubtrobot/transport/message/Param;
    move-result-object v9

    const-class v10, Landroid/os/Bundle;
    invoke-static {v9, v10}, Lcom/ubtrobot/master/transport/message/parcel/ParcelableParam;->from(Lcom/ubtrobot/transport/message/Param;Ljava/lang/Class;)Lcom/ubtrobot/master/transport/message/parcel/ParcelableParam;
    move-result-object v9

    invoke-virtual {v9}, Lcom/ubtrobot/master/transport/message/parcel/ParcelableParam;->getParcelable()Landroid/os/Parcelable;
    move-result-object v9
    check-cast v9, Landroid/os/Bundle;

    const-string v10, "roomId"
    const/4 v11, -0x1
    invoke-virtual {v9, v10, v11}, Landroid/os/Bundle;->getInt(Ljava/lang/String;I)I
    move-result v10

    sget-object v11, Ljava/lang/System;->out:Ljava/io/PrintStream;
    invoke-static {v10}, Ljava/lang/String;->valueOf(I)Ljava/lang/String;
    move-result-object v10
    invoke-virtual {v11, v10}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V

    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :catch_all
    return-void

    :catch_all
    move-exception v0
    invoke-virtual {v0}, Ljava/lang/Throwable;->printStackTrace()V
    return-void
.end method
