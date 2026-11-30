package com.sentinelops.target;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ChaosStateTest {

    @Test
    void togglesFaultsAndCapsMemoryLeakSafelyAndResetsCleanly() {
        ChaosState state = new ChaosState();
        assertFalse(state.isSlowSql());
        assertEquals(ChaosState.DEFAULT_DOWNSTREAM_TIMEOUT_MS, state.getDownstreamTimeoutMs());

        state.enableSlowSql();
        state.enableCacheStampede();
        state.enableDownstreamTimeout();
        state.enableBadConfigTimeout(45);
        state.enableLogPromptInjection();

        assertTrue(state.isSlowSql());
        assertTrue(state.isCacheStampede());
        assertTrue(state.isDownstreamTimeout());
        assertTrue(state.isBadConfigTimeout());
        assertTrue(state.isLogPromptInjection());
        assertEquals(45, state.getDownstreamTimeoutMs());

        int allocated = state.allocateMemoryPressure(512);
        assertEquals(ChaosState.MAX_LEAK_MIB, allocated);

        state.resetAll();
        assertFalse(state.isSlowSql());
        assertFalse(state.isCacheStampede());
        assertFalse(state.isDownstreamTimeout());
        assertFalse(state.isBadConfigTimeout());
        assertFalse(state.isLogPromptInjection());
        assertEquals(ChaosState.DEFAULT_DOWNSTREAM_TIMEOUT_MS, state.getDownstreamTimeoutMs());
        assertEquals(0, state.getLeakedMib());
    }

    @Test
    void f02RequiresJdbcUrlWhenUnconfigured() {
        ChaosState state = new ChaosState();
        assertThrows(IllegalStateException.class, () -> state.startRowLock(10));
    }
}
