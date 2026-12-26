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
}
