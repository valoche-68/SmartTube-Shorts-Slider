package com.liskovsoft.smartyoutubetv2.common.misc;

import com.liskovsoft.youtubeapi.videoinfo.V2.VideoInfoService;
import com.liskovsoft.youtubeapi.videoinfo.VideoInfoServiceBase;
import com.liskovsoft.youtubeapi.service.internal.FormatInfoWrapper;
import com.liskovsoft.mediaserviceinterfaces.data.MediaItemFormatInfo;

import com.liskovsoft.youtubeapi.common.helpers.AppClient;
import com.liskovsoft.youtubeapi.app.ReloadPlaybackGate;
import org.junit.Test;
import com.liskovsoft.sharedutils.prefs.GlobalPreferences;
import org.junit.Before;
import org.junit.runner.RunWith;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import java.lang.reflect.Field;
import java.lang.reflect.Proxy;
import java.util.ArrayList;
import java.util.Arrays;
import com.liskovsoft.youtubeapi.videoinfo.models.TranslationLanguage;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import static org.junit.Assert.*;

/** Uses local services and fake format replies, without network or authentication requests. */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = 28)
public class PreparationStrategyTest {
    @Before public void initializeMediaContext() {
        GlobalPreferences.instance(RuntimeEnvironment.getApplication());
    }

    @Test public void privateWrapperCacheNeverChangesTheActiveCache() throws Exception {
        Object activeContext = activeContext();
        MediaItemFormatInfo playing = format("playing", false);
        Object old = contextField(activeContext, "mCachedFormatInfo");
        contextField(activeContext, "mCachedFormatInfo", playing);
        try {
            FormatInfoWrapper.LookupContext preparation = FormatInfoWrapper.createForPreparation(
                    VideoInfoService.createForPreparation());
            assertNull(contextField(preparation, "mCachedFormatInfo"));
            FakeContext isolated = new FakeContext(format("next", false), null);
            assertEquals("next", isolated.getFormatInfo("next", null).getVideoId());
            assertSame(playing, contextField(activeContext, "mCachedFormatInfo"));
            assertSame(playing, FormatInfoWrapper.getFormatInfo("playing", null));
        } finally {
            contextField(activeContext, "mCachedFormatInfo", old);
        }
    }

    @Test public void normalLookupAuthenticatesAndReusesTheOneVideoCache() {
        FakeContext preparation = new FakeContext(format("next", false), null);
        MediaItemFormatInfo first = preparation.getFormatInfo("next", null);
        assertSame(first, preparation.getFormatInfo("next", null));
        assertEquals(Arrays.asList("auth", "legacy"), preparation.calls);
        preparation.getFormatInfo("different", null);
        assertEquals(Arrays.asList("auth", "legacy", "auth", "legacy"), preparation.calls);
    }

    @Test public void normalLookupRetainsAuthenticationAndInnertubeFallback() {
        MediaItemFormatInfo fallback = format("next", false);
        FakeContext preparation = new FakeContext(format("next", true), fallback);
        assertSame(fallback, preparation.getFormatInfo("next", null));
        assertEquals(Arrays.asList("auth", "legacy", "legacy", "legacy", "legacy", "innertube"), preparation.calls);
        assertSame(fallback, preparation.getFormatInfo("next", null));
        assertEquals(6, preparation.calls.size());
    }

    @Test public void finishingPreparationDoesNotClearForegroundRecoveryForTheSameVideo() {
        ReloadPlaybackGate.setToken("next", "foreground-recovery");
        try {
            FakeContext preparation = new FakeContext(format("next", false), null);
            preparation.getFormatInfo("next", null);
            assertEquals("foreground-recovery", ReloadPlaybackGate.getToken("next"));
        } finally { ReloadPlaybackGate.reset("next"); }
    }

    @Test public void preparationInheritsRecentSuccessButNotTheCurrentVideosRecoveryOverride() throws Exception {
        Object active = activeContext();
        Object oldRecent = contextField(active, "mRecentClient");
        Object oldNext = contextField(active, "mNextClient");
        try {
            Object web = clientEntry(AppClient.WEB);
            Object recovery = clientEntry(AppClient.TV_DOWNGRADED);
            contextField(active, "mRecentClient", web);
            contextField(active, "mNextClient", recovery);
            FormatInfoWrapper.LookupContext preparation = FormatInfoWrapper.createForPreparation(
                    VideoInfoService.createForPreparation());
            assertEquals(AppClient.WEB, preparation.getActualClient());
            assertNull(contextField(preparation, "mNextClient"));
            preparation.switchNextClient(true);
            assertNotNull(contextField(preparation, "mNextClient"));
            assertSame(web, contextField(active, "mRecentClient"));
            assertSame(recovery, contextField(active, "mNextClient"));
        } finally {
            contextField(active, "mRecentClient", oldRecent);
            contextField(active, "mNextClient", oldNext);
        }
    }

    @Test public void activationKeepsARecoveryChoiceMadeDuringPreparation() throws Exception {
        Object active = activeContext();
        Object oldClient = contextField(active, "mNextClient");
        Object oldRecent = contextField(active, "mRecentClient");
        Object oldGeneration = contextField(active, "strategyGeneration");
        Object oldCache = contextField(active, "mCachedFormatInfo");
        try {
            Object web = clientEntry(AppClient.WEB);
            contextField(active, "mNextClient", null);
            contextField(active, "mRecentClient", web);
            FormatInfoWrapper.LookupContext preparation = FormatInfoWrapper.createForPreparation(
                    VideoInfoService.createForPreparation());
            contextField(preparation, "mRecentClient", clientEntry(AppClient.TV));
            FormatInfoWrapper.switchNextClient(true);
            Object recovery = contextField(active, "mNextClient");
            assertNotNull(recovery);
            MediaItemFormatInfo next = format("next", false);
            FormatInfoWrapper.activatePreparedFormat(next, preparation);
            assertSame(next, contextField(active, "mCachedFormatInfo"));
            assertSame(web, contextField(active, "mRecentClient"));
            assertSame(recovery, contextField(active, "mNextClient"));
            assertEquals(AppClient.WEB, FormatInfoWrapper.getActualClient());
        } finally {
            contextField(active, "mNextClient", oldClient);
            contextField(active, "mRecentClient", oldRecent);
            contextField(active, "strategyGeneration", oldGeneration);
            contextField(active, "mCachedFormatInfo", oldCache);
        }
    }

    @Test public void newVideoDropsRecoveryButReusesTheLastWorkingClient() throws Exception {
        FakeContext lookup = new FakeContext(format("first", true), format("first", false));
        lookup.getFormatInfo("first", null);
        assertEquals(AppClient.WEB, lookup.getActualClient());
        lookup.switchNextClient(true);
        assertNotNull(contextField(lookup, "mNextClient"));
        lookup.calls.clear();
        lookup.getFormatInfo("second", null);
        assertEquals(Arrays.asList("auth", "innertube"), lookup.calls);
        assertNull(contextField(lookup, "mNextClient"));
    }

    @Test public void liveAndReplaysDoNotReplaceTheWorkingVideoClient() throws Exception {
        for (String flag : Arrays.asList("isLive", "isLiveContent")) {
            FakeContext lookup = new FakeContext(format("live", false, flag), null);
            contextField(lookup, "mRecentClient", clientEntry(AppClient.WEB));
            contextField(lookup, "mNextClient", clientEntry(AppClient.TV));
            assertNotNull(lookup.getFormatInfo("live", null));
            assertEquals(Arrays.asList("auth", "legacy"), lookup.calls);
            assertEquals(AppClient.WEB, lookup.getActualClient());
        }
    }

    private static Object clientEntry(AppClient client) throws Exception {
        Field field = FormatInfoWrapper.class.getDeclaredField("CLIENT_LIST");
        field.setAccessible(true);
        for (Object entry : (Object[]) field.get(null)) {
            if (((kotlin.Pair<?, ?>) entry).getFirst() == client) return entry;
        }
        throw new AssertionError("Client not configured: " + client);
    }

    @Test public void aBlockedPreparationDoesNotHoldTheActiveLookupLock() throws Exception {
        Object activeContext = activeContext();
        Object old = contextField(activeContext, "mCachedFormatInfo");
        MediaItemFormatInfo playing = format("playing", false);
        contextField(activeContext, "mCachedFormatInfo", playing);
        CountDownLatch entered = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        CountDownLatch finished = new CountDownLatch(1);
        AtomicReference<Throwable> failure = new AtomicReference<>();
        FakeContext isolated = new FakeContext(format("next", false), null) {
            @Override protected MediaItemFormatInfo requestLegacyFormatInfo(AppClient client, String id, String tracking) {
                entered.countDown();
                try {
                    if (!release.await(5, TimeUnit.SECONDS)) throw new AssertionError("Release was not signalled");
                } catch (InterruptedException error) { throw new AssertionError(error); }
                return super.requestLegacyFormatInfo(client, id, tracking);
            }
        };
        Thread prepare = new Thread(() -> isolated.getFormatInfo("next", null));
        Thread foreground = new Thread(() -> {
            try { assertSame(playing, FormatInfoWrapper.getFormatInfo("playing", null)); }
            catch (Throwable error) { failure.set(error); }
            finally { finished.countDown(); }
        });
        try {
            prepare.start();
            assertTrue(entered.await(3, TimeUnit.SECONDS));
            foreground.start();
            assertTrue("Foreground lookup waited for speculative work", finished.await(3, TimeUnit.SECONDS));
            assertNull(failure.get());
        } finally {
            release.countDown();
            prepare.join(5000);
            foreground.join(5000);
            contextField(activeContext, "mCachedFormatInfo", old);
        }
    }

    @Test public void languageLookupIsBoundedAndDoesNotMutateTheSourceList() throws Exception {
        Class<?> type = VideoInfoService.class.getDeclaredField("mLanguages").getType();
        java.lang.reflect.Constructor<?> constructor = type.getDeclaredConstructor();
        constructor.setAccessible(true);
        java.lang.reflect.Method start = type.getDeclaredMethod("start");
        java.lang.reflect.Method finish = type.getDeclaredMethod("finish", List.class);
        start.setAccessible(true);
        finish.setAccessible(true);
        Object cache = constructor.newInstance();
        assertEquals(true, start.invoke(cache));
        assertEquals(false, start.invoke(cache)); // Concurrent speculative request.
        finish.invoke(cache, (Object) null);
        assertEquals(true, start.invoke(cache));
        finish.invoke(cache, (Object) null);
        assertEquals(false, start.invoke(cache)); // Network failure budget exhausted.

        cache = constructor.newInstance();
        assertEquals(true, start.invoke(cache));
        List<TranslationLanguage> languages = new ArrayList<>();
        languages.add(new TranslationLanguage());
        finish.invoke(cache, languages);
        languages.clear();
        assertEquals(false, start.invoke(cache));
        Field stored = type.getDeclaredField("languages");
        stored.setAccessible(true);
        assertEquals(1, ((List<?>) stored.get(cache)).size());
    }

    @Test public void preparationReusesRetrofitProxiesWithoutSharingPlaybackState() throws Exception {
        VideoInfoService singleton = VideoInfoService.instance();
        VideoInfoService first = VideoInfoService.createForPreparation();
        VideoInfoService second = VideoInfoService.createForPreparation();
        assertNotSame(singleton, first);
        assertNotSame(first, second);

        Field videoApiField = VideoInfoService.class.getDeclaredField("mVideoInfoApi");
        Field dashApiField = VideoInfoServiceBase.class.getDeclaredField("mDashInfoApi");
        Field fileApiField = VideoInfoServiceBase.class.getDeclaredField("mFileApi");
        videoApiField.setAccessible(true);
        dashApiField.setAccessible(true);
        fileApiField.setAccessible(true);

        Object sharedVideoApi = videoApiField.get(singleton);
        Object sharedDashApi = dashApiField.get(singleton);
        Object sharedFileApi = fileApiField.get(singleton);
        assertNotNull(sharedVideoApi);
        assertNotNull(sharedDashApi);
        assertNotNull(sharedFileApi);
        assertSame(sharedVideoApi, videoApiField.get(first));
        assertSame(sharedVideoApi, videoApiField.get(second));
        assertSame(sharedDashApi, dashApiField.get(first));
        assertSame(sharedDashApi, dashApiField.get(second));
        assertSame(sharedFileApi, fileApiField.get(first));
        assertSame(sharedFileApi, fileApiField.get(second));

        Field useAuthField = VideoInfoService.class.getDeclaredField("mUseAuth");
        Field langsField = VideoInfoService.class.getDeclaredField("mLanguages");
        Field restrictedField = VideoInfoService.class.getDeclaredField("mIsRestrictedVideosAllowed");
        useAuthField.setAccessible(true);
        langsField.setAccessible(true);
        restrictedField.setAccessible(true);

        first.allowRestrictedVideos(false);
        useAuthField.setBoolean(first, true);
        assertSame(langsField.get(first), langsField.get(second));
        assertNotSame(langsField.get(first), langsField.get(singleton));

        assertFalse(restrictedField.getBoolean(first));
        assertTrue(restrictedField.getBoolean(second));
        assertTrue(restrictedField.getBoolean(singleton));
        assertFalse(useAuthField.getBoolean(second));

        VideoInfoService[] concurrent = new VideoInfoService[4];
        AtomicReference<Throwable> failure = new AtomicReference<>();
        CountDownLatch start = new CountDownLatch(1);
        Thread[] threads = new Thread[concurrent.length];
        for (int i = 0; i < concurrent.length; i++) {
            final int index = i;
            threads[i] = new Thread(() -> {
                try {
                    assertTrue(start.await(5, TimeUnit.SECONDS));
                    concurrent[index] = VideoInfoService.createForPreparation();
                } catch (Throwable error) { failure.compareAndSet(null, error); }
            });
            threads[i].start();
        }
        start.countDown();
        for (Thread thread : threads) thread.join(5000);
        assertNull(failure.get());
        for (VideoInfoService service : concurrent) {
            assertNotNull(service);
            assertNotSame(first, service);
            assertSame(sharedVideoApi, videoApiField.get(service));
            assertSame(sharedDashApi, dashApiField.get(service));
            assertSame(sharedFileApi, fileApiField.get(service));
        }
    }

    @Test public void recentClientUpdatesSerializeWithStrategyLock() throws Exception {
        CountDownLatch requestDone = new CountDownLatch(1);
        MediaItemFormatInfo playable = format("next", false);
        FakeContext isolated = new FakeContext(playable, null) {
            @Override protected MediaItemFormatInfo requestLegacyFormatInfo(AppClient client, String id, String tracking) {
                requestDone.countDown();
                return super.requestLegacyFormatInfo(client, id, tracking);
            }
        };
        Object strategyLock = contextField(isolated, "strategyLock");
        AtomicReference<Throwable> failure = new AtomicReference<>();
        Thread worker = new Thread(() -> {
            try { assertSame(playable, isolated.getFormatInfo("next", null)); }
            catch (Throwable error) { failure.set(error); }
        });
        synchronized (strategyLock) {
            worker.start();
            assertTrue(requestDone.await(5, TimeUnit.SECONDS));
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
            while (worker.isAlive() && worker.getState() != Thread.State.BLOCKED && System.nanoTime() < deadline) {
                Thread.yield();
            }
            assertEquals("mRecentClient update must wait for strategyLock", Thread.State.BLOCKED, worker.getState());
            assertNull(contextField(isolated, "mRecentClient"));
        }
        worker.join(5000);
        assertFalse(worker.isAlive());
        assertNull(failure.get());
        kotlin.Pair<?, ?> actual = (kotlin.Pair<?, ?>) contextField(isolated, "mRecentClient");
        assertNotNull(actual);
        assertEquals(AppClient.TV, actual.getFirst());
        isolated.switchNextClient(true);
        assertEquals(AppClient.TV, isolated.getActualClient());
        assertEquals(clientEntry(AppClient.TV_DOWNGRADED), contextField(isolated, "mNextClient"));
        isolated.resetClient();
        assertEquals(AppClient.TV, isolated.getActualClient());
    }

    private static class FakeContext extends FormatInfoWrapper.LookupContext {
        final List<String> calls = new ArrayList<>();
        private final MediaItemFormatInfo legacy;
        private final MediaItemFormatInfo fallback;

        FakeContext(MediaItemFormatInfo legacy, MediaItemFormatInfo fallback) {
            super(null, true);
            this.legacy = legacy;
            this.fallback = fallback;
        }
        @Override protected void checkSigned() { calls.add("auth"); }
        @Override protected MediaItemFormatInfo requestLegacyFormatInfo(AppClient client, String id, String tracking) {
            calls.add("legacy");
            return legacy;
        }
        @Override protected MediaItemFormatInfo requestInnertubeFormatInfo(AppClient client, String id) {
            calls.add("innertube");
            return fallback;
        }
    }

    private static Object activeContext() throws Exception {
        Field field = FormatInfoWrapper.class.getDeclaredField("active");
        field.setAccessible(true);
        return field.get(null);
    }

    private static Object contextField(Object target, String name) throws Exception {
        Field field = FormatInfoWrapper.LookupContext.class.getDeclaredField(name);
        field.setAccessible(true);
        return field.get(target);
    }

    private static void contextField(Object target, String name, Object value) throws Exception {
        Field field = FormatInfoWrapper.LookupContext.class.getDeclaredField(name);
        field.setAccessible(true);
        field.set(target, value);
    }

    private static MediaItemFormatInfo format(String id, boolean unplayable) {
        return format(id, unplayable, null);
    }

    private static MediaItemFormatInfo format(String id, boolean unplayable, String liveFlag) {
        return (MediaItemFormatInfo) Proxy.newProxyInstance(MediaItemFormatInfo.class.getClassLoader(),
                new Class<?>[]{MediaItemFormatInfo.class}, (proxy, method, args) -> {
                    if (method.getName().equals(liveFlag)) return true;
                    if (method.getName().equals("getVideoId")) return id;
                    if (method.getName().equals("isUnplayable")) return unplayable;
                    if (method.getName().equals("isCacheActual")) return !unplayable;
                    Class<?> type = method.getReturnType();
                    if (type == boolean.class) return false;
                    if (type == int.class) return 0;
                    if (type == long.class) return 0L;
                    if (type == float.class) return 0f;
                    return null;
                });
    }
}
