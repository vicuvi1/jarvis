package app.jarvis.phone.logic

import java.net.URI
import java.net.URISyntaxException

/** Where the PC's page is ("https://name.tailnet.ts.net:8765"), and the pairing code when the QR code had one. */
data class PcAddress(val origin: String, val code: String = "")

private val HOST = Regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")
private val CODE = Regex("^code=(\\d{6})$")

/**
 * What the QR code of the panel "Your phone" holds, or what was typed: only https, and only a PC in the
 * user's own Tailscale network (a name that ends in .ts.net). Null for anything else.
 * testHosts: plain http to these hosts is fine too; only the debug build has any (TestHosts.kt).
 */
fun readPcAddress(text: String, testHosts: Set<String> = emptySet()): PcAddress? {
    val typed = text.trim()
    val address = try {
        URI(if ("://" in typed) typed else "https://$typed")
    } catch (_: URISyntaxException) {
        return null
    }
    val host = address.host?.lowercase() ?: return null
    val scheme = address.scheme?.lowercase()
    val forTests = scheme == "http" && host in testHosts
    val ours = scheme == "https" && host.endsWith(".ts.net") && HOST.matches(host)
    if (!(ours || forTests)) return null
    if (address.userInfo != null || address.query != null || address.path !in listOf("", "/")) return null
    if (address.port == 0 || address.port > 65535) return null
    val code = address.fragment?.let { CODE.matchEntire(it)?.groupValues?.get(1) ?: return null } ?: ""
    val port = if (address.port > 0) ":${address.port}" else ""
    return PcAddress("$scheme://$host$port", code)
}
