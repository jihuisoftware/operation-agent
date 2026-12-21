package org.operations.inbox;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.Binder;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import java.io.FileNotFoundException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

public final class ShareProvider extends ContentProvider {
    @Override public boolean onCreate() { return true; }

    @Override public Cursor query(Uri uri, String[] columns, String selection, String[] args, String order) {
        if (Binder.getCallingUid() != 2000) throw new SecurityException();
        String route = uri.getLastPathSegment();
        if (!("article".equals(route) || "current".equals(route) || "metrics".equals(route)
                || "draft".equals(route) || "draft-feedback".equals(route)) ||
            !("content://org.operations.inbox.reference/" + route).equals(uri.toString()) ||
            columns != null || selection != null || args != null || order != null) throw new IllegalArgumentException();
        FutureTask<String> task = new FutureTask<>(() -> {
            if ("draft".equals(route)) return DraftActivity.snapshot();
            if ("draft-feedback".equals(route)) return DraftActivity.feedback();
            ShareActivity activity = ShareActivity.current;
            return activity == null ? "closed" : activity.snapshot(route);
        });
        new Handler(Looper.getMainLooper()).post(task);
        MatrixCursor result = new MatrixCursor(new String[]{"reference"});
        try {
            result.addRow(new String[]{task.get(2, TimeUnit.SECONDS)});
        } catch (Exception unavailable) {
            task.cancel(false);
            result.addRow(new String[]{"closed"});
        }
        return result;
    }

    @Override public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (Binder.getCallingUid() != 2000) throw new SecurityException();
        String nonce = uri.getLastPathSegment();
        String channel = uri.getPathSegments().size() == 2 ? uri.getPathSegments().get(0) : "";
        if (!"w".equals(mode) || nonce == null || !nonce.matches("[a-f0-9-]{36}") ||
            !("draft".equals(channel) || "trial".equals(channel) || "reply".equals(channel)) ||
            !("content://org.operations.inbox.reference/" + channel + "/" + nonce).equals(uri.toString())) {
            throw new FileNotFoundException();
        }
        return DraftActivity.accept(nonce, channel);
    }

    @Override public String getType(Uri uri) { return null; }
    @Override public Uri insert(Uri uri, ContentValues values) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri uri, String where, String[] args) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri uri, ContentValues values, String where, String[] args) { throw new UnsupportedOperationException(); }
}
