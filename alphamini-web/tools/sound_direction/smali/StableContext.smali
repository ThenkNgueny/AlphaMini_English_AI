.class public LStableContext;
.super Landroid/content/ContextWrapper;

.method public constructor <init>(Landroid/content/Context;)V
    .registers 2
    invoke-direct {p0, p1}, Landroid/content/ContextWrapper;-><init>(Landroid/content/Context;)V
    return-void
.end method

.method public getApplicationContext()Landroid/content/Context;
    .registers 1
    return-object p0
.end method
