# Alpha Mini camera integration

## Verified architecture

The legacy web assumption `LAN CMD 109 -> 1109 -> Agora room` is not the camera path used by this robot firmware. That path has been removed from the active worker.

Reverse engineering of `VideoLive.apk` shows the realtime path is:

1. MainApp requests camera startup.
2. MainApp calls MasterSkill `/startavatar`.
3. `AvatarServicer` starts `VideoLiveManager`.
4. `VideoManagerImpl` logs in to Tencent iLive, explicitly selects `E_ChannelIMSDK`, and creates a room.
5. The robot camera is configured at approximately 640x368, 25 FPS.
6. `AVVideoCtrl.AfterPreviewListener` receives the real camera preview buffer.
7. `VideoLiveManager.snapshot()` converts that live NV21 buffer to JPEG through `SavePictureTask`.

The robot is the broadcaster. The extracted robot application contains no non-Tencent receiver that calls `joinRoom`.

## Browser implications

A modern TRTC Web SDK is not a drop-in receiver for this legacy iLive session. The robot explicitly uses the legacy IM channel. Historical Tencent interoperability guidance indicates that an old WebRTC receiver would need to use the matching IM channel mode (`useCloud: 0`).

A realtime receiver also needs dynamic room/login data such as room ID, SDK application/account information, user identity and user signature. These credentials must not be embedded as static browser secrets.

## Implemented verified-frame fallback

The active web worker now has a no-fake-media fallback:

1. SDK command 9 requests a real camera picture.
2. The generated `TakePictureResponse` is parsed using the bundled protobuf schema; only `isSuccess`, `code`, and `picPath` are used.
3. The worker uploads/runs a short Python script through robot tool port 8801.
4. Primary path: CMD 36 exposes the robot HTTP file service and the worker fetches the exact JPEG produced by CMD 9. If that firmware path is unavailable, the 8801 callback helper remains as compatibility fallback.
5. The worker verifies JPEG SOI/EOI and parses width/height before publishing the frame.
6. A producer keeps requesting real frames and exposes them as MJPEG; `stream_ready` becomes true only after a verified JPEG exists.
7. The Camera page independently fetches and decodes `/camera/frame` before attaching `/camera/mjpeg`, so LIVE cannot be triggered by connectivity or session metadata alone.
8. The active Camera frontend/backend no longer invokes `/startavatar`; VideoLive/Tencent work remains research-only.

The previous unverified `robot:8892/latest.jpg` assumption is no longer used.

## Realtime work prepared

`tools/video_live_trigger.py` is prepared to start the bundled `Test2Activity`, whose single Start action calls MasterSkill `/startavatar`. This requires hardware validation because the robot is currently offline.

Two possible realtime completion paths remain:

- Legacy Tencent receiver: trigger `/startavatar`, obtain room ID and dynamic login credentials, then join the same `E_ChannelIMSDK` room with a compatible legacy receiver and forward decoded video to the web.
- Robot-side raw-frame bridge: hook or extend the existing `AfterPreviewListener`/snapshot path and stream the NV21/JPEG frames over LAN to the web backend. This avoids dependence on an obsolete cloud viewer stack and is the preferred engineering direction if the robot package can be extended safely.

## Hardware reconnect test

When a robot is available on the same LAN:

1. Verify port 8800 SDK and port 8801 tool access.
2. Open Camera page; it must remain OFFLINE until a valid JPEG is received.
3. Call camera start. Confirm command 9 returns a non-empty robot `picPath`.
4. Confirm robot->PC callback receives JPEG bytes and dimensions.
5. Verify multiple sequential frames visually change as the robot/camera scene changes.
6. Measure sustainable frame cadence.
7. Trigger `VideoLive` `/startavatar`, capture logs/room ID, and verify the camera preview opens.
8. Test legacy receiver feasibility or proceed with raw-frame bridge.
