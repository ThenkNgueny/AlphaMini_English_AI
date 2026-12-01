.class public LSoundDirectionMain;
.super Ljava/lang/Object;

.method public static main([Ljava/lang/String;)V
    .registers 10

    :try_start
    invoke-static {}, Landroid/os/Looper;->prepareMainLooper()V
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

    invoke-static {}, Lcom/ubtrobot/speech/SpeechApi;->get()Lcom/ubtrobot/speech/SpeechApi;
    move-result-object v5
    new-instance v6, LSoundDirectionReceiver;
    invoke-direct {v6}, LSoundDirectionReceiver;-><init>()V
    invoke-virtual {v5, v6}, Lcom/ubtrobot/speech/SpeechApi;->subscribeEvent(Lcom/ubtrobot/speech/receivers/WakeupAngelReceiver;)V

    sget-object v7, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v8, "WAKE_ANGLE_FALLBACK_READY"
    invoke-virtual {v7, v8}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V
    :try_end
    .catch Ljava/lang/Throwable; {:try_start .. :try_end} :fatal

    :doa_try_start
    invoke-static {}, Lcom/ubtrobot/master/Master;->get()Lcom/ubtrobot/master/Master;
    move-result-object v5
    invoke-virtual {v5}, Lcom/ubtrobot/master/Master;->getGlobalContext()Lcom/ubtrobot/master/context/MasterContext;
    move-result-object v5

    new-instance v6, LMasterDoaReceiver;
    invoke-direct {v6}, LMasterDoaReceiver;-><init>()V
    const-string v7, "/microphone-array/wakeupAngle"
    invoke-interface {v5, v6, v7}, Lcom/ubtrobot/master/context/MasterContext;->subscribe(Lcom/ubtrobot/master/event/EventReceiver;Ljava/lang/String;)V

    sget-object v7, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v8, "MASTER_DOA_READY"
    invoke-virtual {v7, v8}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V
    :doa_try_end
    .catch Ljava/lang/Throwable; {:doa_try_start .. :doa_try_end} :doa_failed

    goto :ready

    :doa_failed
    move-exception v5
    sget-object v6, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v7, "MASTER_DOA_UNAVAILABLE"
    invoke-virtual {v6, v7}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V
    invoke-virtual {v5}, Ljava/lang/Throwable;->printStackTrace()V

    :ready
    sget-object v7, Ljava/lang/System;->out:Ljava/io/PrintStream;
    const-string v8, "SOUND_DIRECTION_READY"
    invoke-virtual {v7, v8}, Ljava/io/PrintStream;->println(Ljava/lang/String;)V
    invoke-static {}, Landroid/os/Looper;->loop()V
    return-void

    :fatal
    move-exception v0
    invoke-virtual {v0}, Ljava/lang/Throwable;->printStackTrace()V
    return-void
.end method