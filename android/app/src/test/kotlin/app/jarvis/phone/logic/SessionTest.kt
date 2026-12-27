package app.jarvis.phone.logic

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SessionTest {
    private val listening = Session(byName = true)
    private val call = Session(byName = false)

    @Test
    fun listeningShowsWhatThePcSays() {
        assertEquals("Connecting to your PC…", listening.words)
        assertEquals("calling", listening.stateForPage)
        val joined = listening.after(Happened.Joined)
        assertEquals("Listening…", joined.words)
        val waiting = joined.after(Happened.PcSaid("waiting"))
        assertEquals("waiting", waiting.stateForPage)
        assertEquals("Say “Jarvis” and what you want", waiting.words)
        assertEquals("Jarvis is listening", waiting.title)
        assertEquals("Stop listening", waiting.stopWords)
        assertEquals(waiting, waiting.after(Happened.PcSaid("dancing")))
    }

    @Test
    fun otherSoundIsQuieterOnlyWhileJarvisSpeaks() {
        val joined = listening.after(Happened.Joined)
        assertFalse(joined.after(Happened.PcSaid("thinking")).speaking)
        assertTrue(joined.after(Happened.PcSaid("speaking")).speaking)
        assertFalse(joined.after(Happened.PcSaid("speaking")).after(Happened.Dropped()).speaking)
    }

    @Test
    fun listeningGoesOnThroughEverythingButAPcThatForgotThePhone() {
        val noLine = listening.after(Happened.Dropped())
        assertEquals(Phase.CALLING_BACK, noLine.phase)
        assertEquals("I can't reach your PC. I keep trying…", noLine.words)
        val refused = listening.after(Happened.Dropped(503, "Jarvis can't take a live call now."))
        assertEquals(Phase.CALLING_BACK, refused.phase)
        assertEquals("Jarvis can't take a live call now.", refused.words)
        assertEquals(Phase.CALLING_BACK, listening.after(Happened.Dropped(PRIVATE_CHAT, "Private chat is on.")).phase)
        assertEquals(Phase.ON, refused.after(Happened.Joined).phase)
        assertEquals("", refused.after(Happened.Joined).problem)
        assertEquals(Phase.OVER, listening.after(Happened.Dropped(NOT_PAIRED)).phase)
        assertEquals(Phase.OVER, listening.after(Happened.Joined).after(Happened.Dropped(NOT_PAIRED)).phase)
    }

    @Test
    fun aCallWithoutALineEndsSoThePageCanTakeTurns() {
        val refused = call.after(Happened.Dropped(503, "Jarvis can't take a live call now."))
        assertEquals(Phase.OVER, refused.phase)
        assertEquals("Jarvis can't take a live call now.", refused.problem)
        assertEquals(Phase.OVER, call.after(Happened.Dropped()).phase)
    }

    @Test
    fun aCallThatHadALineCallsBack() {
        val dropped = call.after(Happened.Joined).after(Happened.PcSaid("listening")).after(Happened.Dropped())
        assertEquals(Phase.CALLING_BACK, dropped.phase)
        assertEquals("Calling Jarvis back…", dropped.words)
        assertEquals("calling", dropped.stateForPage)
        assertEquals("End", dropped.stopWords)
        assertEquals(Phase.OVER, call.after(Happened.Joined).after(Happened.Dropped(PRIVATE_CHAT, "Private chat is on.")).phase)
    }

    @Test
    fun aPhoneCallPausesItAndItGoesOnAfter() {
        val paused = listening.after(Happened.Joined).after(Happened.PcSaid("waiting")).after(Happened.PhoneCallBegan)
        assertEquals(Phase.PAUSED, paused.phase)
        assertFalse(paused.awake)
        assertEquals("Paused while your phone is in a call", paused.words)
        assertEquals(paused, paused.after(Happened.Dropped()))
        assertEquals(paused, paused.after(Happened.PcSaid("speaking")))
        val after = paused.after(Happened.PhoneCallEnded)
        assertEquals(Phase.CALLING_BACK, after.phase)
        assertTrue(after.awake)
        assertEquals(listening, listening.after(Happened.PhoneCallEnded))
    }

    @Test
    fun nothingHappensToASessionThatIsOver() {
        val over = listening.after(Happened.Dropped(NOT_PAIRED))
        assertEquals(over, over.after(Happened.PhoneCallBegan))
        assertEquals(over, over.after(Happened.Dropped()))
        assertFalse(over.awake)
    }

    @Test
    fun whatEndedStaysEndedWhateverComesLate() {
        val stopped = listening.after(Happened.Joined).after(Happened.Dropped(NOT_PAIRED))
        assertEquals(Phase.OVER, stopped.phase)
        for (late in listOf(Happened.Joined, Happened.PcSaid("speaking"), Happened.Dropped(), Happened.Dropped(503, "busy"),
            Happened.PhoneCallBegan, Happened.PhoneCallEnded)) {
            assertEquals(stopped, stopped.after(late))
        }
        assertFalse(stopped.awake)
        val refused = call.after(Happened.Dropped(PRIVATE_CHAT, "Private chat is on at the PC."))
        assertEquals(refused, refused.after(Happened.Joined)) // a "connected" that was on its way
    }

    @Test
    fun aPhoneCallComesBeforeALineThatJoinsOrDrops() {
        val paused = listening.after(Happened.Joined).after(Happened.PhoneCallBegan)
        assertEquals(Phase.PAUSED, paused.phase)
        assertEquals(paused, paused.after(Happened.Joined))
        assertEquals(paused, paused.after(Happened.Dropped()))
        assertEquals(paused, paused.after(Happened.PcSaid("listening")))
        assertFalse(paused.awake)
        val back = paused.after(Happened.PhoneCallEnded)
        assertEquals(Phase.CALLING_BACK, back.phase)
        assertEquals(Phase.ON, back.after(Happened.Joined).phase)
    }

    @Test
    fun aPcThatIsAwayIsNotAMicrophoneProblem() {
        val away = listening.after(Happened.Dropped())
        assertEquals("I can't reach your PC. I keep trying…", away.words)
        assertTrue(away.awake)
        assertEquals("calling", away.stateForPage)
    }
}
