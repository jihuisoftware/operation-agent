package org.operations.lessonlab;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.Binder;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

public final class LessonProvider extends ContentProvider {
    @Override public boolean onCreate() { return true; }

    private String access(String method, String trial) {
        // Android shell only. The manifest permission also excludes ordinary applications.
        if (Binder.getCallingUid() != 2000) throw new SecurityException();
        long expires = SystemClock.elapsedRealtime() + 1500;
        FutureTask<String> task = new FutureTask<>(() -> {
            LessonActivity activity = LessonActivity.current;
            if (activity == null || !activity.ready() || SystemClock.elapsedRealtime() >= expires) return "closed";
            if (trial != null) {
                long now = SystemClock.elapsedRealtime();
                boolean ok = "saveCard".equals(method)
                    ? activity.lesson.save(activity.getPreferences(android.content.Context.MODE_PRIVATE), trial, now)
                    : activity.lesson.run(trial, now);
                if (!ok) return "closed";
                activity.refresh();
            }
            return activity.lesson.snapshot(SystemClock.elapsedRealtime());
        });
        new Handler(Looper.getMainLooper()).post(task);
        try {
            return task.get(2, TimeUnit.SECONDS);
        } catch (Exception unavailable) {
            task.cancel(false);
            return "closed";
        }
    }

    @Override public Cursor query(Uri uri, String[] columns, String selection, String[] args, String order) {
        if (!"/lesson".equals(uri.getPath()) || selection != null || args != null || order != null) throw new IllegalArgumentException();
        MatrixCursor rows = new MatrixCursor(new String[]{"lesson"});
        rows.addRow(new String[]{access(null, null)});
        return rows;
    }

    @Override public Bundle call(String method, String arg, Bundle extras) {
        if (arg == null || !("rehearse".equals(method) && arg.length() <= 50
                || "saveCard".equals(method) && arg.length() == 69)) throw new IllegalArgumentException();
        Bundle result = new Bundle();
        result.putBoolean("received", !"closed".equals(access(method, arg)));
        return result;
    }

    @Override public String getType(Uri uri) { return null; }
    @Override public Uri insert(Uri uri, ContentValues values) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri uri, String where, String[] args) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri uri, ContentValues values, String where, String[] args) { throw new UnsupportedOperationException(); }
}
