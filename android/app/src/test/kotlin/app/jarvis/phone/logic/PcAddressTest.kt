package app.jarvis.phone.logic

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PcAddressTest {
    @Test
    fun theQrCodeGivesTheAddressAndTheCode() {
        assertEquals(PcAddress("https://desk.tail1234.ts.net:8765", "123456"), readPcAddress("https://desk.tail1234.ts.net:8765/#code=123456"))
    }

    @Test
    fun aTypedAddressNeedsNoHttps() {
        assertEquals(PcAddress("https://desk.tail1234.ts.net:8765"), readPcAddress("  Desk.Tail1234.ts.net:8765 "))
        assertEquals(PcAddress("https://desk.tail1234.ts.net"), readPcAddress("https://desk.tail1234.ts.net/"))
    }

    @Test
    fun onlyHttpsAndOnlyTheUsersOwnNetwork() {
        for (wrong in listOf(
            "http://desk.tail1234.ts.net:8765", "https://example.com", "https://ts.net.example.com", "https://evil-ts.net",
            "https://desk.ts.net.evil.com:8765", "https://user@desk.tail1234.ts.net", "https://desk.tail1234.ts.net/other",
            "https://desk.tail1234.ts.net/?next=x", "https://desk.tail1234.ts.net/#code=12", "https://desk.tail1234.ts.net/#x",
            "javascript:alert(1)", "file:///sdcard/x", "https://desk..ts.net", "https://-desk.ts.net", "https://desk.tail1234.ts.net:99999",
            "https://192.168.1.5:8765", "", "   ", "desk ts.net",
        )) assertNull(wrong, readPcAddress(wrong))
    }

    @Test
    fun aTestHostIsOnlyKnownWhereItIsNamed() {
        assertNull(readPcAddress("http://10.0.2.2:8765"))
        assertEquals(PcAddress("http://10.0.2.2:8765", "654321"), readPcAddress("http://10.0.2.2:8765/#code=654321", setOf("10.0.2.2")))
        assertNull("https to a test host isn't https to the PC", readPcAddress("https://10.0.2.2:8765", setOf("10.0.2.2")))
        assertNull(readPcAddress("http://desk.tail1234.ts.net", setOf("10.0.2.2")))
    }
}
