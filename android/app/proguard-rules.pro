# WebRTC's own code (C++) calls these classes by name, so the shrinker can't see that they are used.
# Without org.jni_zero the app stops the moment a line is opened.
-keep class org.webrtc.** { *; }
-keep class org.jni_zero.** { *; }
-dontwarn org.webrtc.**
-dontwarn org.jni_zero.**
