/** Sample JavaScript file for the code-tools tests. */

class SchedulerService {
    /** Schedules things. */
    run(job) {
        return job.execute();
    }

    _cleanup() {
        // Private helper.
    }
}

function helper(x) {
    return x + 1;
}

const decorated = () => {
    return null;
};

const MESSAGE = "héllo — wörld ✓ 日本語";
