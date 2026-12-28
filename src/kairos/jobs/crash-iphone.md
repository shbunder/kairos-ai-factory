name: Crash search, iPhone
group: The running product
sentence: Crashes and dead ends, by using the app in the simulator
every: week
day: 4
at: 04:15
minutes: 90
cost: 6
findings: 3
needs: xcodebuild
---
Ways to break the app by using it.

Build the app from your copy and run it in the simulator, on data you made up. Then use it as an impatient person would: tap twice, go back halfway, turn the phone, send the app to the background and bring it back, end it while it saves, take the connection away, refuse a permission, use the largest text size, the dark look and the smallest phone, and paste a very long text.

Read the log of the app and its crash reports, and not only what you see. Begin with what changed since the session before you.

A finding is a crash, a screen that hangs, lost input, or a point from which there is no way on. Give the shortest steps from a fresh start, the model and system version of the simulator, how often it happened out of how many tries, and the lines of the crash report that name the project's own code. End the simulators you started.
