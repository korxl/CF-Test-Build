#import <Foundation/Foundation.h>
#include <unistd.h>

__attribute__((constructor))
static void CFMainLoaded(void) {
    @autoreleasepool {
        NSString *bundleIdentifier = [[NSBundle mainBundle] bundleIdentifier];
        if (![bundleIdentifier isEqualToString:@"com.ScarletWork.CounterFlame"]) {
            return;
        }

        static const char message[] = "[CF] loaded\n";
        (void)write(STDERR_FILENO, message, sizeof(message) - 1);
    }
}
