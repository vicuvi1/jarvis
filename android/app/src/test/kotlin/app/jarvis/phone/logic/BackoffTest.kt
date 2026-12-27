package app.jarvis.phone.logic

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class BackoffTest {
    @Test
    fun theFirstTriesComeFastLikeThePagesOwn() {
        assertEquals(listOf(300L, 1000L, 2000L, 4000L, 8000L), (0..4).map(::waitBeforeTry))
    }

    @Test
    fun aPcThatSleepsIsAskedTwiceAMinuteAndNeverLessOften() {
        assertEquals(30000L, waitBeforeTry(6))
        assertEquals(30000L, waitBeforeTry(100000))
        assertEquals(300L, waitBeforeTry(-1))
        assertTrue((0..50).zipWithNext().all { (one, next) -> waitBeforeTry(one) <= waitBeforeTry(next) })
    }

    @Test
    fun theWaitIsSpreadALittleAndStaysBetweenItsEnds() {
        for (tries in 0..8) {
            val plain = waitBeforeTry(tries)
            assertEquals(plain, waitBeforeTry(tries, 0.5))
            assertEquals((plain * 0.8).toLong(), waitBeforeTry(tries, 0.0))
            assertEquals((plain * 1.2).toLong(), waitBeforeTry(tries, 1.0))
            assertTrue((0..100).all { waitBeforeTry(tries, it / 100.0) in (plain * 0.8).toLong()..(plain * 1.2).toLong() })
        }
        assertEquals(waitBeforeTry(3, 0.0), waitBeforeTry(3, -4.0)) // a chance outside 0..1 is one of its ends
        assertEquals(36000L, waitBeforeTry(1000, 7.0))
    }
}
