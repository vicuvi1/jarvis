package app.jarvis.phone.logic

/** Where the line is. */
enum class Phase { CALLING, ON, CALLING_BACK, PAUSED, OVER }

/**
 * One time of listening for the name (byName), or one call. The line's service keeps it and shows it:
 * in the notification, and on the page's call screen.
 * pcState: what the PC said last (PC_STATES); problem: the PC's own sentence when it refused.
 */
data class Session(val byName: Boolean, val phase: Phase = Phase.CALLING, val pcState: String = "",
                   val problem: String = "", val joinedOnce: Boolean = false) {

    /** What the page's ring shows: the PC's state, or "calling" while there is no line. */
    val stateForPage: String get() = if (phase == Phase.ON && pcState.isNotEmpty()) pcState else "calling"

    /** One plain sentence about now. */
    val words: String get() = when (phase) {
        Phase.CALLING -> if (byName) "Connecting to your PC…" else "Calling Jarvis…"
        Phase.CALLING_BACK -> problem.ifEmpty { if (byName) "I can't reach your PC. I keep trying…" else "Calling Jarvis back…" }
        Phase.PAUSED -> "Paused while your phone is in a call"
        Phase.OVER -> "Ended"
        Phase.ON -> when (pcState) {
            "waiting" -> "Say “Jarvis” and what you want"
            "hearing" -> "I hear you…"
            "thinking" -> "Jarvis is thinking…"
            "speaking" -> "Jarvis is speaking…"
            else -> "Listening…"
        }
    }

    val title: String get() = if (byName) "Jarvis is listening" else "Talking to Jarvis"

    val stopWords: String get() = if (byName) "Stop listening" else "End"

    /** Other sound gets quieter only while Jarvis speaks. */
    val speaking: Boolean get() = phase == Phase.ON && pcState == "speaking"

    /** The microphone and the phone's processor are needed, except while a phone call has them. */
    val awake: Boolean get() = phase != Phase.PAUSED && phase != Phase.OVER
}

/** What can happen to a session. */
sealed interface Happened {
    data object Joined : Happened
    data class PcSaid(val state: String) : Happened
    /** status: the PC's HTTP answer to the offer, 0 when there was none (no network, a line that broke). */
    data class Dropped(val status: Int = 0, val problem: String = "") : Happened
    data object PhoneCallBegan : Happened
    data object PhoneCallEnded : Happened
}

const val NOT_PAIRED = 401
const val PRIVATE_CHAT = 403

/**
 * The session after something happened. Listening for the name goes on until the user ends it or the PC
 * no longer knows this phone. A call that never got a line ends (the page then takes turns); one that
 * had a line calls back.
 *
 * Which wins when two things happen close together: the user's Stop and a PC that forgot the phone (OVER)
 * over everything; a phone call (PAUSED) over a line that joins or drops; a dropped line over what the PC
 * said before. So a "connected" that arrives late never brings an ended session back.
 */
fun Session.after(event: Happened): Session = when (event) {
    // What came first wins: an ended session stays ended, and a line that joins during a phone call waits for its end
    Happened.Joined -> if (phase == Phase.OVER || phase == Phase.PAUSED) this
    else copy(phase = Phase.ON, pcState = "", problem = "", joinedOnce = true)
    is Happened.PcSaid -> if (phase == Phase.ON && event.state in PC_STATES) copy(pcState = event.state) else this
    is Happened.Dropped -> when {
        phase == Phase.PAUSED || phase == Phase.OVER -> this
        event.status == NOT_PAIRED -> copy(phase = Phase.OVER)
        !byName && (!joinedOnce || event.status == PRIVATE_CHAT) -> copy(phase = Phase.OVER, problem = event.problem)
        else -> copy(phase = Phase.CALLING_BACK, pcState = "", problem = event.problem)
    }
    Happened.PhoneCallBegan -> if (phase == Phase.OVER) this else copy(phase = Phase.PAUSED, pcState = "")
    Happened.PhoneCallEnded -> if (phase == Phase.PAUSED) copy(phase = Phase.CALLING_BACK, problem = "") else this
}
