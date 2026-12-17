#import <AppKit/AppKit.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int showError(NSString *message) {
    fprintf(stderr, "%s\n", message.UTF8String);
    [NSApplication sharedApplication];
    [NSApp activateIgnoringOtherApps:YES];
    NSAlert *alert = [[NSAlert alloc] init];
    alert.messageText = @"Adobe Stock Batch Manager";
    alert.informativeText = message;
    [alert runModal];
    return EXIT_FAILURE;
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        NSBundle *bundle = NSBundle.mainBundle;
        NSString *root = [bundle objectForInfoDictionaryKey:@"StockManagerProjectRoot"];
        if (root.length == 0) {
            return showError(@"The app has no project directory. Run the macOS build script again.");
        }

        NSString *bin = [root stringByAppendingPathComponent:@".venv/bin"];
        NSString *python = [bin stringByAppendingPathComponent:@"python"];
        NSString *script = [root stringByAppendingPathComponent:@"stock_batch_manager.py"];
        NSFileManager *files = NSFileManager.defaultManager;
        if (![files isExecutableFileAtPath:python] || ![files isReadableFileAtPath:script]) {
            return showError([NSString stringWithFormat:@"Set up the project and its .venv at %@, or rebuild the app for the new location.", root]);
        }

        NSString *nodeBin = [bundle objectForInfoDictionaryKey:@"StockManagerNodeBin"];
        NSString *inheritedPath = NSProcessInfo.processInfo.environment[@"PATH"] ?: @"";
        NSArray<NSString *> *paths = @[bin,
            [NSHomeDirectory() stringByAppendingPathComponent:@".local/bin"],
            @"/opt/homebrew/bin", @"/usr/local/bin", @"/usr/bin", @"/bin",
            inheritedPath, nodeBin ?: @""];
        NSString *path = [[paths filteredArrayUsingPredicate:[NSPredicate predicateWithFormat:@"length > 0"]]
            componentsJoinedByString:@":"];
        setenv("PATH", path.UTF8String, 1);
        if (chdir(root.fileSystemRepresentation) != 0) {
            return showError([NSString stringWithFormat:@"Could not open %@: %s", root, strerror(errno)]);
        }

        const char **arguments = calloc((size_t)argc + 2, sizeof(*arguments));
        if (arguments == NULL) {
            return showError(@"Could not allocate startup arguments.");
        }
        arguments[0] = python.fileSystemRepresentation;
        arguments[1] = script.fileSystemRepresentation;
        int next = 2;
        for (int index = 1; index < argc; ++index) {
            if (strncmp(argv[index], "-psn_", 5) != 0) {
                arguments[next++] = argv[index];
            }
        }
        execv(arguments[0], (char *const *)arguments);
        int error = errno;
        free(arguments);
        return showError([NSString stringWithFormat:@"Could not start Python: %s", strerror(error)]);
    }
}
