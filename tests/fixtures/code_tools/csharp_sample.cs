using System;

namespace MyApp
{
    // TODO: add error handling
    public class Greeter
    {
        private string _name;

        public Greeter(string name)
        {
            _name = name;
        }

        // FIXME: use resources
        public void Greet()
        {
            // TODO: localize
            Console.WriteLine("héllo " + _name);
        }
    }

    public class LoudGreeter
    {
        public void Greet()
        {
            Console.WriteLine("HELLO wörld");
        }
    }

    public interface IShape
    {
        double Area();
    }

    public struct Point
    {
        public int X;
    }

    public static class Helper
    {
        public static int DoWork()
        {
            return 0;
        }
    }

    public static class Entry
    {
        public static void Main()
        {
            var g = new Greeter("wörld");
            g.Greet();
            int result = Helper.DoWork();
            Console.WriteLine(result);
        }
    }
}
