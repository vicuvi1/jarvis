package app.jarvis.phone.logic

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

private const val TOKEN = "mT3x_Qe-9aVbK2pLr8sWd5yHn1cJf6gZo0uIi7tEEEE"

class MessagesTest {
    @Test
    fun whatThePageAsks() {
        assertEquals(FromPage.Look(true), readFromPage("""{"do":"look","dark":true}"""))
        assertEquals(FromPage.Microphone(true), readFromPage("""{"do":"microphone","byName":true}"""))
        assertEquals(FromPage.Listens, readFromPage("""{"do":"listens"}"""))
        assertEquals(FromPage.Open(true, TOKEN), readFromPage("""{"do":"open","byName":true,"token":"$TOKEN"}"""))
        assertEquals(FromPage.Open(false, TOKEN), readFromPage("""{"do":"open","token":"$TOKEN"}"""))
        assertEquals(FromPage.Open(true, TOKEN, 7), readFromPage("""{"do":"open","byName":true,"token":"$TOKEN","n":7}"""))
        assertEquals(FromPage.Open(false, TOKEN, 0), readFromPage("""{"do":"open","token":"$TOKEN","n":-3}"""))
        assertEquals(FromPage.Session, readFromPage("""{"do":"session"}"""))
        assertEquals(FromPage.AppSettings, readFromPage("""{"do":"settings","page":"anything"}"""))
        assertEquals(listOf("session", "settings", "ring"),
            JSONObject(ToPage.version("0.10.0")).getJSONArray("can").let { can -> (0 until can.length()).map(can::getString) })
        assertEquals(FromPage.Ring(true, true, TOKEN), readFromPage("""{"do":"ring","on":true,"ask":true,"token":"$TOKEN"}"""))
        assertEquals(FromPage.Ring(false, false, TOKEN), readFromPage("""{"do":"ring","on":false,"token":"$TOKEN"}"""))
        assertEquals(FromPage.Rings("q1W2e3R4t5Y6u7I8o9P0aA"), readFromPage("""{"do":"rings","id":"q1W2e3R4t5Y6u7I8o9P0aA"}"""))
        assertEquals(FromPage.Rings(""), readFromPage("""{"do":"rings","id":""}"""))
        assertEquals(FromPage.Done, readFromPage("""{"do":"done"}"""))
        assertEquals(FromPage.Quiet, readFromPage("""{"do":"quiet"}"""))
        assertEquals(FromPage.Close, readFromPage("""{"do":"close"}"""))
        assertEquals(FromPage.Forget, readFromPage("""{"do":"forget"}"""))
        assertEquals(FromPage.Tailscale, readFromPage("""{"do":"tailscale"}"""))
        assertEquals(FromPage.Version, readFromPage("""{"do":"version"}"""))
        assertEquals(FromPage.Update, readFromPage("""{"do":"update","from":"https://elsewhere.example"}""")) // where from is never the page's choice
        assertEquals(FromPage.Save("0123456789abcdef", "Trip.pdf", TOKEN),
            readFromPage("""{"do":"save","id":"0123456789abcdef","name":"Trip.pdf","token":"$TOKEN"}"""))
    }

    @Test
    fun whatDoesNotFitIsDropped() {
        for (wrong in listOf(
            "", "hello", "[]", "{}", """{"do":"run","what":"rm"}""", """{"do":"look"}""", """{"do":"look","dark":"yes"}""",
            """{"do":"open","byName":true}""", """{"do":"open","token":""}""", """{"do":"open","token":"short"}""",
            """{"do":"rings"}""", """{"do":"rings","id":"a b"}""", """{"do":"open","token":"${TOKEN}\r\nHost: evil"}""", """{"do":"open","token":"$TOKEN $TOKEN"}""",
            """{"do":"save","id":"../../etc/passwd","name":"x","token":"$TOKEN"}""", """{"do":"save","id":"0123456789ABCDEF","name":"x","token":"$TOKEN"}""",
            """{"do":"save","id":"0123456789abcdef","token":"$TOKEN"}""", """{"do":"look","dark":true,"pad":"${"x".repeat(100_000)}"}""",
        )) assertNull(wrong.take(60), readFromPage(wrong))
    }

    @Test
    fun whatThePcSendsToTheClosedApp() {
        val id = "q1W2e3R4t5Y6u7I8o9P0aA"
        assertEquals(FromInbox.Ring(id, "The laundry is done.", 45),
            readInbox("""data: {"type":"ring","id":"$id","words":"The laundry is done.","secs":45}"""))
        assertEquals(120, (readInbox("""data: {"type":"ring","id":"$id","secs":99999}""") as FromInbox.Ring).secs)
        assertEquals(FromInbox.Over(id), readInbox("""data: {"type":"ring_over","id":"$id","state":"missed"}"""))
        assertEquals(FromInbox.Notice("Jarvis", "Your timer is over.", "home", ""),
            readInbox("""data: {"type":"notice","title":"Jarvis","body":"Your timer is over.","tab":"../x"}"""))
        assertEquals(FromInbox.Notice("Jarvis", "I called you.", "chat", "ring"),
            readInbox("""data: {"type":"notice","title":"Jarvis","body":"I called you.","tab":"chat","tag":"ring"}"""))
        assertEquals(1798761600123, (readInbox("""data: {"type":"notice","title":"Jarvis","body":"Later.","id":1798761600123}""") as FromInbox.Notice).id)
        assertEquals(FromInbox.Seen(1798761600123), readInbox("""data: {"type":"seen","id":1798761600123}"""))
        assertEquals(FromInbox.Unpaired, readInbox("""data: {"type":"bye"}"""))
        for (wrong in listOf("", ": still here", "data: ", "data: {", """data: {"type":"closing"}""", """data: {"type":"ring","id":"a b"}""",
            """{"type":"bye"}""", """data: {"type":"notice","title":"x"}""", """data: {"type":"seen"}""")) assertNull(wrong, readInbox(wrong))
        assertNull(goodRing("../../x"))
        assertEquals(id, goodRing(id))
    }

    @Test
    fun aFileNameIsOnlyAName() {
        assertEquals("passwd", fileName("../../etc/passwd"))
        assertEquals("notes.txt", fileName("C:\\Users\\me\\notes.txt"))
        assertEquals("ab.pdf", fileName("a\u0000b?.pdf"))
        assertEquals("file", fileName("..."))
        assertEquals(120, fileName("x".repeat(500)).length)
    }

    @Test
    fun whatThePcSaysOverTheLine() {
        assertEquals(FromPc.State("waiting"), readFromPc("""{"type":"state","state":"waiting"}"""))
        assertEquals(FromPc.Heard("What time is it?", "r1"), readFromPc("""{"type":"heard","text":"What time is it?","request_id":"r1"}"""))
        for (wrong in listOf("", "{", """{"type":"state","state":"dancing"}""", """{"type":"state"}""", """{"type":"heard","text":"x"}""",
            """{"type":"run"}""", """{"state":"waiting"}""")) assertNull(wrong, readFromPc(wrong))
    }

    @Test
    fun whatTheAppTellsThePageIsJsonThePageKnows() {
        val insets = JSONObject(ToPage.insets(40, 0, 24, 0))
        assertEquals("insets", insets.getString("type"))
        assertEquals(40, insets.getInt("top"))
        assertEquals(24, insets.getInt("bottom"))
        val refused = JSONObject(ToPage.notOpened(503, "Jarvis can't take a \"live\" call now."))
        assertEquals("open", refused.getString("type"))
        assertEquals(false, refused.getBoolean("ok"))
        assertEquals(503, refused.getInt("status"))
        assertEquals("Jarvis can't take a \"live\" call now.", refused.getString("error"))
        assertEquals(true, JSONObject(ToPage.opened()).getBoolean("ok"))
        assertEquals("r1", JSONObject(ToPage.heard("Hi", "r1")).getString("request_id"))
        assertEquals("thinking", JSONObject(ToPage.state("thinking", "Jarvis is thinking…")).getString("state"))
    }

    @Test
    fun theOfferAndItsAnswer() {
        val offer = JSONObject(offerBody("v=0\r\nm=audio", true))
        assertEquals("offer", offer.getString("type"))
        assertEquals("v=0\r\nm=audio", offer.getString("sdp"))
        assertEquals(true, offer.getBoolean("by_name"))
        assertEquals("v=0", readAnswer("""{"type":"answer","sdp":"v=0"}"""))
        assertNull(readAnswer("""{"type":"offer","sdp":"v=0"}"""))
        assertNull(readAnswer("""{"error":"no"}"""))
        assertNull(readAnswer("<html>"))
        assertEquals("Jarvis can't take a live call now.", readProblem("""{"error":"Jarvis can't take a live call now."}"""))
        assertEquals("", readProblem("<html>"))
    }

    @Test
    fun theAnswerToAnOpenSaysWhichOneItAnswers() {
        assertEquals(7, JSONObject(ToPage.opened(7)).getInt("n"))
        assertEquals(0, JSONObject(ToPage.opened()).getInt("n")) // an app asked by a page from before the numbers
        val refused = JSONObject(ToPage.notOpened(403, "Private chat is on", 9))
        assertEquals(listOf(false, 403, "Private chat is on", 9),
            listOf(refused.getBoolean("ok"), refused.getInt("status"), refused.getString("error"), refused.getInt("n")))
    }

    @Test
    fun aPageThatComesBackLearnsWhereTheServiceReallyIs() {
        assertEquals(false, JSONObject(ToPage.session(null)).getBoolean("on"))
        val listening = JSONObject(ToPage.session(Session(byName = true).after(Happened.Joined).after(Happened.PcSaid("waiting"))))
        assertEquals(listOf(true, true, "waiting"),
            listOf(listening.getBoolean("on"), listening.getBoolean("byName"), listening.getString("state")))
        val calling = JSONObject(ToPage.session(Session(byName = false)))
        assertEquals(listOf(true, false, "calling", "Calling Jarvis…"),
            listOf(calling.getBoolean("on"), calling.getBoolean("byName"), calling.getString("state"), calling.getString("words")))
    }

    @Test
    fun aMessageFromANewerPageIsDroppedAndNothingElseHappens() {
        assertNull(readFromPage("""{"do":"mute","on":true}"""))
        assertNull(readFromPage("""{"do":"session2"}"""))
    }
}
